"""Invented people only: three kinds of yearly earnings, side by side."""

import json
import math
import pickle
import traceback
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.earnings_recorder import (
    ACCOUNTS,
    ROW_COLUMNS,
    Amount,
    EarningsHistory,
    EarningsHistoryError,
    labor_rows,
)
from populace_dynamics.engine.accounting import PopulationEventKind as Kind
from populace_dynamics.engine.accounting import reconcile_period
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_IMMIGRANT,
)
from populace_dynamics.engine.forward_earnings import ForwardEarningsGenerator
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.engine.steps import apply_earnings
from populace_dynamics.forward_earnings_history import ForwardEarningsHistory
from populace_dynamics.open_population.events import FlowEvent
from populace_dynamics.person_identity import PersonIdentity, PersonIdentityMap
from populace_dynamics.wage_path import WagePathError

# Each person's weight equals their number.
ANNA, BEN, CLEO, DAN, EVA, FAY, GUS = range(1, 8)
ENDS = {
    "labor": ("labor", "labor"),
    "covered": ("covered_least", "covered_most"),
    "earnings_test": ("earnings_test", "earnings_test"),
}
CASE_ONE = {
    ANNA: (50_000.0, 50_000.0, 50_000.0, 50_000.0),
    BEN: (60_000.0, 0.0, 0.0, 60_000.0),
    CLEO: (20_000.0, 30_000.0, 30_000.0, 20_000.0),
    DAN: (25_000.0, 18_000.0, 25_000.0, None),
}


#: INVENTED indexes on which pay keeps its amount.
FLAT = dict.fromkeys(range(2010, 2031), 1.0)
ONE = "wage_index_factor=1.0"


def projected_rows(frame, baseline=FLAT, law=FLAT):
    """A projected year on the flat indexes, unless a test names others."""
    return labor_rows(frame, baseline_index=baseline, law_index=law)


def person_row(
    person_id, year, amounts, *, weight=None, origin="reported", age=40
):
    """One row: labor, least and most covered, earnings test; None: unknown."""
    labor, least, most, test = amounts
    reasons = ("source_missing", "coverage_unresolved")
    row = {
        "person_id": person_id,
        "year": year,
        "age": age,
        "weight": float(person_id) if weight is None else weight,
        "labor": labor,
        "covered_least": least,
        "covered_most": most,
        "earnings_test": test,
    }
    for account, reason in zip(
        ACCOUNTS, (*reasons, "earnings_test_unresolved"), strict=True
    ):
        missing = row[ENDS[account][0]] is None
        row[f"{account}_origin"] = "unknown" if missing else origin
        row[f"{account}_note"] = reason if missing else None
    return row


def as_rows(rows):
    """Give a list of rows the types that the record asks for."""
    frame = pd.DataFrame(rows, columns=ROW_COLUMNS, dtype=object)
    for name in ("person_id", "year", "age"):
        frame[name] = frame[name].astype("int64")
    for name in ("weight", *ROW_COLUMNS[4:8]):
        frame[name] = frame[name].astype("float64")
    return frame


def case_rows(year, *people):
    """The people of the first case, 40 in 2010, and Fay, born in 2012; the
    others have no known earnings."""
    born = {FAY: 2012} if year >= 2012 else {}
    return as_rows(
        [
            person_row(
                person,
                year,
                (
                    (0.0,) * 4
                    if person in born
                    else CASE_ONE.get(person, (None,) * 4)
                ),
                age=year - born.get(person, 1970),
            )
            for person in people
        ]
    )


def opened(run_id="invented"):
    return EarningsHistory.start(
        case_rows(2010, ANNA, BEN, CLEO, DAN), run_id=run_id
    )


def enters(person_id, year, kind=Kind.SCHEDULED_ENTRY, weight=None):
    entry_kind = {
        Kind.BIRTH: ENTRY_KIND_BIRTH,
        Kind.SCHEDULED_ENTRY: ENTRY_KIND_IMMIGRANT,
    }[kind]
    weight = float(person_id) if weight is None else weight
    return FlowEvent(person_id, year, kind, weight, entry_kind)


def leaves(person_id, year, kind=Kind.DEATH, weight=None):
    weight = float(person_id) if weight is None else weight
    return FlowEvent(person_id, year, kind, weight)


def of_another_kind(event):
    """An event that ``FlowEvent`` itself would refuse."""
    object.__setattr__(event, "kind", Kind.OTHER_EXIT)
    object.__setattr__(event, "entry_kind", "moved")
    return event


def with_a_length_of_time(field):
    """Ben's death, but one of its numbers is a number of days."""
    event = leaves(BEN, 2011)
    number = int(getattr(event, field))
    object.__setattr__(event, field, np.timedelta64(number, "D"))
    return event


def second_case():
    """2010 to 2013: two leave, two come and stay a while, one passes by."""
    return (
        opened()
        .append(
            case_rows(2011, ANNA, CLEO, DAN, EVA),
            year=2011,
            events=[leaves(BEN, 2011), enters(EVA, 2011)],
        )
        .append(
            case_rows(2012, ANNA, CLEO, DAN, FAY),
            year=2012,
            events=[
                leaves(EVA, 2012, Kind.EMIGRATION),
                enters(FAY, 2012, Kind.BIRTH),
                enters(GUS, 2012),
                leaves(GUS, 2012),
            ],
        )
        .append(case_rows(2013, ANNA, CLEO, DAN, FAY), year=2013)
    )


def known(value, origin="reported", note=None):
    state = "known_amount" if value else "known_zero"
    return Amount(value, value, value, state, origin, note)


def child(origin="projected"):
    return Amount(0.0, 0.0, 0.0, "under_15", origin, None)


def unknown(note, origin="unknown", least=None, most=None):
    return Amount(None, least, most, "unknown", origin, note)


def absent(note):
    return Amount(None, None, None, "absent", None, note)


@contextmanager
def expect(reason, person_ids=()):
    """Expect one named refusal about exactly these people."""
    with pytest.raises(EarningsHistoryError) as caught:
        yield
    assert caught.value.reason == reason, str(caught.value)
    assert caught.value.person_ids == tuple(person_ids)


# 1. Three amounts


def test_three_amounts_stay_apart():
    history = opened()

    def three(person):
        return [history.amount(person, 2010, name) for name in ACCOUNTS]

    assert three(ANNA) == [known(50_000.0)] * 3
    assert three(BEN) == [known(60_000.0), known(0.0), known(60_000.0)]
    assert three(CLEO) == [known(20_000.0), known(30_000.0), known(20_000.0)]
    assert three(DAN) == [
        known(25_000.0),
        unknown("coverage_unresolved", "reported", 18_000.0, 25_000.0),
        unknown("earnings_test_unresolved"),
    ]


def test_a_loss_is_known_and_every_amount_tells_its_own_note():
    amounts = (-4_000.0, 0.0, 0.004, -4_000.0)
    row = person_row(ANNA, 2010, amounts, origin="filled")
    row |= dict.fromkeys(("labor_note", "earnings_test_note"), "constant")
    row["covered_note"] = "another"
    history = EarningsHistory.start(as_rows([row]), run_id="invented")
    loss = known(-4_000.0, "filled", "constant")
    assert history.amount(ANNA, 2010, "labor") == loss
    assert history.amount(ANNA, 2010, "earnings_test") == loss
    assert history.amount(ANNA, 2010, "covered") == (
        unknown("coverage_unresolved", "filled", 0.0, 0.004)
    )


def test_counts_give_people_and_weight_by_state():
    counts = opened().counts()
    assert list(counts.columns) == [
        "year",
        "age",
        "account",
        "state",
        "origin",
        "note",
        "people",
        "weight",
    ]

    def of(account):
        rows = counts[counts["account"] == account].drop(
            columns=["account", "age"]
        )
        return list(rows.itertuples(index=False, name=None))

    assert of("covered") == [
        (2010, "known_amount", "reported", None, 2, 4.0),
        (2010, "known_zero", "reported", None, 1, 2.0),
        (2010, "unknown", "reported", "coverage_unresolved", 1, 4.0),
    ]
    assert of("labor") == [(2010, "known_amount", "reported", None, 4, 10.0)]
    assert of("earnings_test") == [
        (2010, "known_amount", "reported", None, 3, 6.0),
        (2010, "unknown", "unknown", "earnings_test_unresolved", 1, 4.0),
    ]


def test_counts_split_unknown_amounts_by_note_and_known_ones_not():
    rows = case_rows(2010, ANNA, BEN, EVA, FAY)
    rows.loc[0, "labor_note"] = "first"
    rows.loc[1, "labor_note"] = "second"
    rows.loc[3, "labor_note"] = "outside_earnings_law"
    counts = EarningsHistory.start(rows, run_id="invented").counts()
    labor = counts[counts["account"] == "labor"]
    assert list(labor["note"]) == [
        None,
        "outside_earnings_law",
        "source_missing",
    ]
    assert list(labor["people"]) == [2, 1, 1]


def test_counts_add_up_weights_without_rounding_on_the_way():
    people = [
        person_row(person, 2010, CASE_ONE[ANNA], weight=0.1)
        for person in range(1, 31)
    ]
    counts = EarningsHistory.start(as_rows(people), run_id="tenths").counts()
    assert list(counts["people"]) == [30, 30, 30]
    # Added one after another, they'd come to a little more.
    assert list(counts["weight"]) == [3.0, 3.0, 3.0]


# 2. Coming and going


def test_people_come_and_go_and_everybody_keeps_a_row():
    history = second_case()
    table = history.table()
    by_year = table.groupby("year")["weight"]
    assert by_year.size().to_dict() == {2010: 4, 2011: 5, 2012: 6, 2013: 4}
    assert by_year.sum().to_dict() == {2010: 10, 2011: 15, 2012: 26, 2013: 14}
    counted = history.counts().groupby(["year", "account"])
    for account in ACCOUNTS:
        assert counted["people"].sum()[2012, account] == 6
        assert counted["weight"].sum()[2012, account] == 26

    for account in ACCOUNTS:

        def told(person, year, account=account):
            return history.amount(person, year, account)

        assert told(BEN, 2010).state != "absent"
        assert told(BEN, 2011) == unknown("died_in_year")
        assert told(BEN, 2012) == told(BEN, 2013) == absent("after_death")
        assert told(EVA, 2010) == unknown("before_entry", None)
        assert told(EVA, 2012) == unknown("emigrated_in_year")
        assert told(EVA, 2013) == unknown("after_emigration", None)
        assert told(FAY, 2011) == absent("not_born")
        assert told(FAY, 2012) == told(FAY, 2013) == child("reported")
        assert told(GUS, 2011) == unknown("before_entry", None)
        assert told(GUS, 2012) == unknown("died_in_year")
        assert told(GUS, 2013) == absent("after_death")


def test_a_row_that_comes_for_the_year_of_an_exit_is_kept():
    rows = case_rows(2011, ANNA, BEN, CLEO, DAN)
    history = opened().append(rows, year=2011, events=[leaves(BEN, 2011)])
    assert history.amount(BEN, 2011, "labor") == known(60_000.0)
    assert len(history.table()) == 8
    assert EarningsHistory.from_json(history.to_json()).digest == (
        history.digest
    )


def test_a_record_goes_on_when_everybody_has_left():
    everybody = (ANNA, BEN, CLEO, DAN)
    nobody = case_rows(2011)
    history = opened().append(
        nobody, year=2011, events=[leaves(who, 2011) for who in everybody]
    )
    history = history.append(case_rows(2012), year=2012)
    assert history.table().groupby("year").size().to_dict() == {
        2010: 4,
        2011: 4,
    }
    again = EarningsHistory.from_json(history.to_json())
    assert again.amount(ANNA, 2012, "covered") == absent("after_death")


# 3. From the projection


def projected(**changes):
    frame = {
        "person_id": [1, 2, 3, 4, 5],
        "year": [2024] * 5,
        "age": [40, 40, 40, 40, 12],
        "weight": [1.5] * 5,
        "earnings": [40_000.0, 0.0, 0.0, 0.0, 0.0],
        "earnings_domain": [True, True, False, None, True],
        "sex": ["f"] * 5,
    }
    return pd.DataFrame(frame | changes)


def test_a_projected_year_becomes_rows_and_an_undrawn_zero_stays_unknown():
    rows = projected_rows(projected())
    history = EarningsHistory.start(rows, run_id="invented")

    def told(person):
        return [history.amount(person, 2024, name) for name in ACCOUNTS]

    assert told(1) == [
        known(40_000.0, "projected", ONE),
        unknown("coverage_unresolved", "projected", 0.0, 40_000.0),
        unknown("earnings_test_unresolved"),
    ]
    assert told(2) == DRAWN_ZERO
    assert told(5) == [child()] * 3
    for person in (3, 4):
        assert told(person) == [unknown("outside_earnings_law")] * 3
    whole = dict.fromkeys(("person_id", "year", "age"), "Int64")
    same = projected_rows(projected().astype(whole))
    pd.testing.assert_frame_equal(same, rows)
    # A placeholder of an undrawn amount may also be missing.
    gaps = projected(earnings=[40_000.0, 0.0, math.nan, math.nan, 0.0])
    pd.testing.assert_frame_equal(projected_rows(gaps), rows)


def test_survey_pay_before_15_is_unknown_and_counted():
    """Two children of 14 and 5 have pay in the survey; a third has none.

    The year goes on, and nobody's amount but theirs is touched."""
    frame = projected(
        year=[2014] * 5,
        age=[40, 14, 5, 14, 15],
        weight=[1.0, 2.0, 4.0, 8.0, 16.0],
        earnings=[40_000.0, 300.0, 0.01, 0.0, 300.0],
        earnings_domain=[True, True, None, False, True],
    )
    history = EarningsHistory.start(
        labor_rows(frame, origin="reported"), run_id="invented"
    )
    for person in (2, 3):
        assert all_three(history, person, 2014) == PAY_BEFORE_15
    assert all_three(history, 4, 2014) == [child("reported")] * 3
    assert history.amount(1, 2014, "labor") == known(40_000.0)
    assert history.amount(5, 2014, "labor") == known(300.0)
    counts = history.counts()
    touched = counts[counts["note"] == "pay_before_15"]
    assert list(
        touched.drop(columns="note").itertuples(index=False, name=None)
    ) == [
        (2014, age, account, "unknown", "unknown", 1, weight)
        for account in ACCOUNTS
        for age, weight in ((5, 4.0), (14, 2.0))
    ]
    again = EarningsHistory.from_json(history.to_json())
    assert again.digest == history.digest


def test_pay_of_a_child_is_refused_in_a_projected_year():
    pay = [40_000.0, 0.0, 0.0, 0.0, 300.0]
    with expect("bad_row", [5]):
        projected_rows(projected(year=[2014] * 5, earnings=pay))
    for wrong in (-300.0, math.inf):
        pay[4] = wrong
        with expect("bad_row", [5]):
            labor_rows(projected(earnings=pay), origin="reported")


def test_survey_pay_that_fits_no_adult_still_stops_the_opening_year():
    """Pay of 500 outside the model; no pay, or a loss, inside it."""
    for person, pay in (
        (3, [0.0, 0.0, 500.0]),
        (1, [math.nan, 0.0, 0.0]),
        (2, [0.0, -300.0, 0.0]),
    ):
        frame = projected(year=[2014] * 5, earnings=[*pay, 0.0, 0.0])
        with expect("bad_row", [person]):
            labor_rows(frame, origin="reported")


def test_projected_pay_moves_to_the_baselines_index_once():
    """The law's index is 100 and the baseline's 110 in 2024, then 125."""
    baseline, law = {2024: 110.0, 2025: 125.0}, {2024: 100.0, 2025: 104.0}
    history = None
    for year, factor in ((2024, 1.1), (2025, 1.25)):
        ages = [year - born for born in (1984, 1984, 1984, 1984, 2012)]
        frame = projected(year=[year] * 5, age=ages)
        rows = projected_rows(frame, baseline, law)
        if history is None:
            history = EarningsHistory.start(rows, run_id="invented")
        else:
            history = history.append(rows, year=year)
        note = f"wage_index_factor={factor}"
        pay = 40_000.0 * factor
        # An odd year's pay was drawn for the year before: 125 / 100.
        assert history.amount(1, year, "labor") == (
            known(pay, "projected", note)
        )
        assert history.amount(1, year, "covered") == (
            unknown("coverage_unresolved", "projected", 0.0, pay)
        )
        assert history.amount(2, year, "labor") == known(
            0.0, "projected", note
        )
        assert history.amount(5, year, "labor") == child()


def test_a_projected_year_without_both_wage_indexes_is_refused():
    for indexes in (
        {},
        {"baseline_index": FLAT},
        {"law_index": FLAT},
    ):
        with expect("wage_path_missing"):
            labor_rows(projected(), **indexes)
        if indexes:
            with expect("bad_row"):
                labor_rows(projected(), origin="reported", **indexes)
    with pytest.raises(WagePathError, match="WAGE_INDEX_MISSING"):
        projected_rows(projected(), baseline={2023: 1.0})


def test_a_child_has_a_known_zero_or_no_place_in_the_record():
    history = EarningsHistory.start(
        as_rows([person_row(ANNA, 2010, (0.0,) * 4, age=14)]),
        run_id="invented",
    )
    assert all_three(history, ANNA, 2010) == [child("reported")] * 3
    for place in range(4):
        for value in (None, 5.0):
            amounts = [0.0] * 4
            amounts[place] = value
            if place == 1:
                amounts[2] = value
            row = person_row(ANNA, 2010, amounts, age=14)
            with expect("bad_row", [ANNA]):
                EarningsHistory.start(as_rows([row]), run_id="invented")


def reasoned(year, age, *notes):
    """Anna's row, unknown in all three accounts, for these reasons."""
    row = person_row(ANNA, year, (None,) * 4, age=age)
    names = (f"{account}_note" for account in ACCOUNTS)
    return as_rows([row | dict(zip(names, notes, strict=True))])


@pytest.mark.parametrize(
    ("year", "age", "notes", "fits"),
    [
        (2014, 14, ["pay_before_15"] * 3, True),
        (2015, 0, ["pay_before_15"] * 3, True),
        (2014, 15, ["pay_before_15"] * 3, False),
        (2014, 14, ["pay_before_15"] * 2 + ["source_missing"], False),
        (2014, 14, ["outside_earnings_law"] * 3, False),
        (2015, 15, ["not_drawn"] * 3, True),
        (2015, 40, ["source_missing"] * 2 + ["not_drawn"], True),
        (2015, 14, ["not_drawn"] * 3, False),
        (2016, 15, ["source_missing"] * 2 + ["not_drawn"], False),
    ],
)
def test_a_reason_stands_only_where_it_can_be_true(year, age, notes, fits):
    rows = reasoned(year, age, *notes)
    if not fits:
        with expect("bad_row", [ANNA]):
            EarningsHistory.start(rows, run_id="invented")
        return
    history = EarningsHistory.start(rows, run_id="invented")
    assert all_three(history, ANNA, year) == [unknown(n) for n in notes]


def test_counts_are_by_age_and_a_childs_zero_is_apart():
    rows = projected_rows(projected())
    counts = EarningsHistory.start(rows, run_id="invented").counts()
    labor = counts[counts["account"] == "labor"].drop(columns="account")
    assert list(labor.itertuples(index=False, name=None)) == [
        (2024, 12, "under_15", "projected", None, 1, 1.5),
        (2024, 40, "known_amount", "projected", None, 1, 1.5),
        (2024, 40, "known_zero", "projected", None, 1, 1.5),
        (2024, 40, "unknown", "unknown", "outside_earnings_law", 2, 3.0),
    ]


def test_the_record_writes_the_age_of_those_who_leave():
    """Ben is 41 and Eva 42; Gus came and died in 2012, his age untold."""
    history = second_case()
    for told in (history, EarningsHistory.from_json(history.to_json())):
        table = told.table().set_index(["person_id", "year"])["age"]
        assert table[BEN, 2011] == 41
        assert table[EVA, 2012] == 42
        assert table[GUS, 2012] is pd.NA
        assert table[FAY, 2012] == 0 and table[FAY, 2013] == 1
        counts = told.counts()
        assert counts[counts["age"].isna()]["people"].tolist() == [1] * 3
    newborn = opened().append(
        case_rows(2011, *HERE),
        year=2011,
        events=[enters(FAY, 2011, Kind.BIRTH), leaves(FAY, 2011)],
    )
    table = newborn.table().set_index(["person_id", "year"])["age"]
    assert table[FAY, 2011] == 0


def test_the_opening_year_leaves_coverage_and_the_earnings_test_open():
    rows = labor_rows(projected(year=[2014] * 5), origin="reported")
    history = EarningsHistory.start(rows, run_id="invented")

    def told(person):
        return [history.amount(person, 2014, name) for name in ACCOUNTS]

    assert told(1) == [
        known(40_000.0),
        unknown("coverage_unresolved", "reported", 0.0, 40_000.0),
        unknown("earnings_test_unresolved"),
    ]
    assert told(2) == [known(0.0)] * 3
    assert told(5) == [child("reported")] * 3
    assert told(3) == told(4) == [unknown("outside_earnings_law")] * 3


@pytest.mark.parametrize(
    ("changes", "person_ids"),
    [
        ({"earnings": [40_000.0, 0.0, 500.0, 0.0, 0.0]}, [3]),
        ({"earnings": [40_000.0, 0.0, 0.0, 500.0, 0.0]}, [4]),
        ({"earnings": [40_000.0, 0.0, 0.0, 0.0, 500.0]}, [5]),
        ({"earnings": [40_000.0, -1.0, 500.0, 0.0, 0.0]}, [2, 3]),
        ({"age": [40, -1, 40, 40, 12]}, [2]),
        ({"earnings": [math.nan, 0.0, 0.0, 0.0, 0.0]}, [1]),
        ({"earnings": [40_000.0, -1.0, 0.0, 0.0, 0.0]}, [2]),
        ({"earnings": [1, 0, 0, 0, 0]}, []),
        ({"earnings_domain": [True, True, False, None, 1]}, []),
        ({"age": [40.0, 40.0, 40.0, 40.0, 12.0]}, []),
        ({"age": pd.array([40, 40, 40, 40, None], dtype="Int64")}, []),
        ({"person_id": [1, 2, 3, 4, 4]}, [4]),
        ({"year": [2024, 2024, 2024, 2024, 2025]}, [5]),
        ({"weight": [1.0, 1.0, 1.0, 1.0, math.nan]}, [5]),
    ],
)
def test_a_projected_year_out_of_order_is_refused(changes, person_ids):
    with expect("bad_row", person_ids):
        projected_rows(projected(**changes))


def test_a_refusal_tells_how_many_people_and_none_of_their_numbers():
    """Person 9871 and 9872 have pay that the frame can't have."""
    frame = projected(
        person_id=[1, 2, 9871, 4, 9872],
        age=[40, 40, 37, 40, 13],
        earnings=[40_000.0, 0.0, 512.5, 0.0, 306.25],
    )
    with pytest.raises(EarningsHistoryError) as caught:
        projected_rows(frame)
    assert caught.value.person_ids == (9871, 9872)
    told = "".join(traceback.format_exception(caught.value))
    for number in ("9871", "9872", "512", "306", " 37", " 13"):
        assert number not in told.rsplit("EarningsHistoryError", 1)[1]
    assert str(caught.value).endswith("(people: 2)")
    assert "PAY_OUTSIDE_MODEL" in str(caught.value)
    assert "PAY_UNDER_15" in str(caught.value)


class Moody(dict):
    """INVENTED: an index that's a tenth higher each time that one asks."""

    asked = 0

    def __getitem__(self, year):
        self.asked += 1
        return 1.0 + self.asked / 10


def test_everybody_gets_the_same_factor_from_an_index_asked_once():
    frame = projected(earnings=[1_000.0] * 2 + [0.0] * 3, year=[2025] * 5)
    baseline = Moody({2025: 0.0})
    rows = projected_rows(frame, baseline)
    assert baseline.asked == 1
    assert list(rows["labor"])[:2] == [1_100.0, 1_100.0]
    law = Moody({2024: 0.0})
    rows = projected_rows(frame, dict.fromkeys(FLAT, 2.2), law)
    assert law.asked == 1
    assert list(rows["labor"])[:2] == [2_000.0, 2_000.0]


def test_a_wage_index_that_is_no_mapping_is_refused():
    for wrong in (1.0, [1.0], "2024"):
        for indexes in ((wrong, FLAT), (FLAT, wrong)):
            with expect("bad_row"):
                projected_rows(projected(), *indexes)


@pytest.mark.parametrize("unit", ["D", "ns"])
def test_a_wage_index_in_lengths_of_time_is_refused(unit):
    """NumPy turns some of them into a number: three days would treble pay."""
    three = {2024: np.timedelta64(3, unit)}
    for indexes in ((three, FLAT), (FLAT, three), (three, three)):
        with expect("bad_row"):
            projected_rows(projected(), *indexes)


def test_a_frame_of_two_years_is_refused_before_an_index_is_asked():
    frame = projected(year=[2024, 2024, 2025, 2024, 2025])
    with expect("bad_row", [3, 5]):
        projected_rows(frame, baseline={2024: 1.0})


def test_a_projected_year_needs_every_column_and_a_known_origin():
    for name in projected().columns.drop("sex"):
        with expect("bad_row"):
            projected_rows(projected().drop(columns=name))
    pair = np.array(["projected", "reported"])
    for origin in ("filled", "unknown", None, pair, pair[:1]):
        with expect("bad_row"):
            labor_rows(projected(), origin=origin)
    with expect("bad_row"):
        projected_rows([1, 2, 3])
    assert projected_rows(projected().iloc[:0]).empty
    in_levels = projected()
    in_levels.columns = pd.MultiIndex.from_product([in_levels, ["pay"]])
    with expect("bad_row"):
        projected_rows(in_levels)


class Drawn:
    """A model for the earnings step that notes whose pay it draws."""

    def __init__(self):
        self.people = set()

    def generate(self, frame, year, rng):
        self.people.update(frame["person_id"].tolist())
        return np.where(frame["person_id"] % 3 == 0, 0.0, 1_234.567)


def test_labor_is_known_exactly_where_the_earnings_step_drew_it():
    markers = (True, False, None)
    grid = [(age, marker) for age in range(30) for marker in markers]
    people = np.arange(len(grid), dtype=np.int64) * 7
    frame = pd.DataFrame(
        {
            "person_id": people,
            "year": np.full(len(grid), 2016, dtype=np.int64),
            "age": [age for age, _ in grid],
            "weight": np.ones(len(grid)),
            "earnings_domain": pd.Series([m for _, m in grid], dtype=object),
        }
    )
    model = Drawn()
    after = apply_earnings(
        frame,
        PeriodContext(1, 2016, 0, {}),
        np.random.default_rng(0),
        model=model,
    )
    history = EarningsHistory.start(projected_rows(after), run_id="invented")
    assert model.people == set(people[45::3].tolist())
    for person, (age, _) in zip(people.tolist(), grid, strict=True):
        pay = 0.0 if person % 3 == 0 else 1_234.567
        assert history.amount(person, 2016, "labor") == (
            known(pay, "projected", ONE)
            if person in model.people
            else child() if age < 15 else unknown("outside_earnings_law")
        )


# Odd years, in which the earnings model only repeats last year's pay

NOT_DRAWN = [unknown("not_drawn")] * 3
PAY_BEFORE_15 = [unknown("pay_before_15")] * 3
DRAWN_ZERO = [known(0.0, "projected", ONE)] + [known(0.0, "projected")] * 2


class EveryOtherYear:
    """Draw 0 in even years; in odd ones follow the project's own law."""

    def generate(self, frame, year, rng):
        if year % 2 == 0:
            return np.zeros(len(frame))
        law = SimpleNamespace(rank_refresh_rho=None)
        return ForwardEarningsGenerator.generate(law, frame, year, rng)


def people_aged(year, ages):
    """People inside the earnings domain, by number and age, without pay."""
    return pd.DataFrame(
        {
            "person_id": list(ages),
            "year": year,
            "age": list(ages.values()),
            "weight": [float(person) for person in ages],
            "earnings": 0.0,
            "earnings_domain": True,
        }
    )


def stepped(frame):
    """The frame after the project's own earnings step."""
    context = PeriodContext(1, int(frame["year"].iloc[0]), 0, {})
    rng = np.random.default_rng(0)
    return apply_earnings(frame, context, rng, model=EveryOtherYear())


def a_year_on(frame):
    return frame.assign(year=frame["year"] + 1, age=frame["age"] + 1)


def all_three(history, person, year):
    return [history.amount(person, year, name) for name in ACCOUNTS]


def test_a_zero_that_nobody_drew_stays_unknown_when_it_is_repeated():
    """Anna is 14 in 2016, so 2017 repeats a 0 that the step only wrote.

    A child's 0 is true at 14. At 15 it isn't, as nobody drew it."""
    frame = stepped(people_aged(2016, {ANNA: 14}))
    history = EarningsHistory.start(projected_rows(frame), run_id="invented")
    loaded = EarningsHistory.from_json(history.to_json())
    for year in (2017, 2018):
        frame = stepped(a_year_on(frame))
        history = history.append(projected_rows(frame), year=year)
        loaded = loaded.append(projected_rows(frame), year=year)
    assert all_three(history, ANNA, 2016) == [child()] * 3
    assert all_three(history, ANNA, 2017) == NOT_DRAWN
    assert all_three(history, ANNA, 2018) == DRAWN_ZERO
    assert loaded.to_json() == history.to_json()
    assert EarningsHistory.from_json(loaded.to_json()).digest == history.digest


def test_a_drawn_zero_stays_known_when_it_is_repeated():
    frame = stepped(people_aged(2016, {ANNA: 15, BEN: 40}))
    history = EarningsHistory.start(projected_rows(frame), run_id="invented")
    history = history.append(
        projected_rows(stepped(a_year_on(frame))), year=2017
    )
    for person in (ANNA, BEN):
        assert all_three(history, person, 2016) == DRAWN_ZERO
        assert all_three(history, person, 2017) == DRAWN_ZERO


def test_an_unknown_amount_stays_unknown_when_a_zero_repeats_it():
    """The caller lacks Eva's pay for 2016; the frame held a 0 for it."""
    history = EarningsHistory.start(case_rows(2016, EVA), run_id="invented")
    rows = projected_rows(stepped(people_aged(2017, {EVA: 47})))
    history = history.append(rows, year=2017)
    assert all_three(history, EVA, 2017) == [unknown("source_missing")] * 3


def test_a_year_at_15_that_nobody_drew_is_unknown_and_counted():
    """In 2014 the survey says 300 for Ben, 14, and 0 for Anna, 14.

    The step repeats both in 2015, when they're 15, and draws in 2016. Cleo,
    15 in 2014, has 300 of the survey's, which 2015 repeats. The wage index
    rises by a tenth."""
    ages = {ANNA: 14, BEN: 14, CLEO: 15, DAN: 15}
    frame = people_aged(2014, ages).assign(earnings=[0.0, 300.0, 300.0, 0.0])
    rows = labor_rows(frame, origin="reported")
    history = EarningsHistory.start(rows, run_id="invented")
    index = {2014: 1.0, 2015: 1.1, 2016: 1.1}
    for year in (2015, 2016):
        frame = stepped(a_year_on(frame))
        if year == 2015:
            assert list(frame["earnings"]) == [0.0, 300.0, 300.0, 0.0]
        rows = projected_rows(frame, index, dict.fromkeys(index, 1.0))
        history = history.append(rows, year=year)
    assert all_three(history, ANNA, 2014) == [child("reported")] * 3
    assert all_three(history, BEN, 2014) == PAY_BEFORE_15
    for person in (ANNA, BEN):
        assert all_three(history, person, 2015) == NOT_DRAWN
        assert history.amount(person, 2016, "labor").state == "known_zero"
    note = "wage_index_factor=1.1"
    assert history.amount(CLEO, 2015, "labor") == (
        known(300.0 * 1.1, "projected", note)
    )
    assert history.amount(DAN, 2015, "labor") == known(0.0, "projected", note)
    counts = history.counts()
    touched = counts[counts["note"] == "not_drawn"]
    assert list(
        touched.drop(columns="note").itertuples(index=False, name=None)
    ) == [
        (2015, 15, account, "unknown", "unknown", 2, 3.0)
        for account in ACCOUNTS
    ]
    again = EarningsHistory.from_json(history.to_json())
    assert again.digest == history.digest


def test_around_15_each_age_gets_its_own_answer():
    """Everybody has 300 in the survey of 2014; the index rises by a tenth."""
    ages = {13: 13, 14: 14, 15: 15, 16: 16}
    frame = people_aged(2014, ages).assign(earnings=300.0)
    rows = labor_rows(frame, origin="reported")
    history = EarningsHistory.start(rows, run_id="invented")
    rows = projected_rows(stepped(a_year_on(frame)), {2015: 1.1}, {2014: 1.0})
    history = history.append(rows, year=2015)
    moved = known(300.0 * 1.1, "projected", "wage_index_factor=1.1")
    for person, first, second in (
        (13, unknown("pay_before_15"), child()),
        (14, unknown("pay_before_15"), unknown("not_drawn")),
        (15, known(300.0), moved),
        (16, known(300.0), moved),
    ):
        assert history.amount(person, 2014, "labor") == first
        assert history.amount(person, 2015, "labor") == second


def test_at_15_only_what_an_input_states_is_known_in_an_odd_year():
    """All pay of 500 is projected, but a public job is reported."""
    rows = [
        person_row(who, 2017, (500.0, 0.0, 0.0, 500.0), origin=how, age=15)
        for who, how in ((ANNA, "projected"), (BEN, "reported"))
    ]
    rows[0]["covered_origin"] = "reported"
    history = EarningsHistory.start(as_rows(rows), run_id="invented")
    nobody, stated = unknown("not_drawn"), known(500.0)
    assert all_three(history, ANNA, 2017) == [nobody, known(0.0), nobody]
    assert all_three(history, BEN, 2017) == [stated, known(0.0), stated]


def with_a_newcomer_of_15(year):
    """Eva joins inside the domain. The project keeps newcomers outside it
    today, where their pay is unknown in every year."""
    frame = people_aged(year - 1, {ANNA: 40})
    rows = labor_rows(frame, origin="reported")
    history = EarningsHistory.start(rows, run_id="invented")
    newcomer = people_aged(year, {EVA: 15})
    frame = stepped(pd.concat([a_year_on(frame), newcomer]))
    events = [enters(EVA, year)]
    history = history.append(projected_rows(frame), year=year, events=events)
    rows = projected_rows(stepped(a_year_on(frame)))
    return history.append(rows, year=year + 1)


def test_a_newcomer_of_15_in_an_even_year_has_a_drawn_zero():
    history = with_a_newcomer_of_15(2016)
    assert all_three(history, EVA, 2016) == DRAWN_ZERO
    assert all_three(history, EVA, 2017) == DRAWN_ZERO


def test_a_newcomer_of_15_in_an_odd_year_waits_for_the_first_draw():
    history = with_a_newcomer_of_15(2017)
    assert all_three(history, EVA, 2017) == NOT_DRAWN
    assert all_three(history, EVA, 2018) == DRAWN_ZERO
    assert all_three(history, ANNA, 2017) == DRAWN_ZERO


@pytest.mark.parametrize(
    ("kind", "in_the_year", "later"),
    [
        (Kind.DEATH, "died_in_year", absent("after_death")),
        (
            Kind.EMIGRATION,
            "emigrated_in_year",
            unknown("after_emigration", None),
        ),
    ],
)
def test_who_leaves_in_the_odd_year_keeps_what_was_known(
    kind, in_the_year, later
):
    """Anna is 14 in 2016 and Ben 40; both leave in 2017."""
    frame = stepped(people_aged(2016, {ANNA: 14, BEN: 40}))
    history = EarningsHistory.start(projected_rows(frame), run_id="invented")
    rows = projected_rows(stepped(a_year_on(frame)))
    events = [leaves(ANNA, 2017, kind), leaves(BEN, 2017, kind)]
    given = history.append(rows, year=2017, events=events)
    assert all_three(given, ANNA, 2017) == NOT_DRAWN
    assert all_three(given, BEN, 2017) == DRAWN_ZERO
    again = EarningsHistory.from_json(given.to_json())
    assert again.digest == given.digest
    written = history.append(rows.iloc[:0], year=2017, events=events)
    for person in (ANNA, BEN):
        assert all_three(written, person, 2017) == [unknown(in_the_year)] * 3
    for ended in (given, written):
        ended = ended.append(rows.iloc[:0], year=2018)
        assert all_three(ended, ANNA, 2018) == [later] * 3


def test_a_record_that_opens_in_an_odd_year_has_no_drawn_zero():
    """Nothing in it shows whether anybody drew the year before."""
    frame = people_aged(2017, {ANNA: 15, BEN: 40})
    for rows, told in (
        (projected_rows(frame), NOT_DRAWN),
        (labor_rows(frame, origin="reported"), [known(0.0)] * 3),
    ):
        history = EarningsHistory.start(rows, run_id="invented")
        for person in (ANNA, BEN):
            assert all_three(history, person, 2017) == told


def test_only_a_projected_zero_of_all_pay_is_taken_as_repeated():
    """Rows that a caller has worked out further keep what they say."""
    hal = 8
    history = EarningsHistory.start(
        case_rows(2016, EVA, GUS, hal), run_id="invented"
    )
    public_job = person_row(
        EVA, 2017, CASE_ONE[BEN], origin="projected", age=47
    )
    assumed = person_row(hal, 2017, (0.0,) * 4, origin="filled", age=47)
    assumed |= {f"{account}_note": "constant" for account in ACCOUNTS}
    no_pay = person_row(
        GUS, 2017, (0.0, 0.0, 0.0, None), origin="projected", age=47
    )
    no_pay["covered_origin"] = "reported"
    rows = as_rows([public_job, assumed, no_pay])
    history = history.append(rows, year=2017)
    assert all_three(history, EVA, 2017) == [
        known(60_000.0, "projected"),
        known(0.0, "projected"),
        known(60_000.0, "projected"),
    ]
    assert (
        all_three(history, hal, 2017) == [known(0.0, "filled", "constant")] * 3
    )
    assert all_three(history, GUS, 2017) == [
        unknown("source_missing"),
        known(0.0, "reported"),
        unknown("earnings_test_unresolved"),
    ]


# 4. Refusals


HERE = (ANNA, BEN, CLEO, DAN)


def days(number):
    """NumPy counts a length of time as a whole number."""
    return np.timedelta64(number, "D")


@pytest.mark.parametrize(
    "year", [2010, 2012, 2009, 2011.0, "2011", True, days(2011)]
)
def test_a_year_out_of_turn_is_refused(year):
    with expect("year_skipped"):
        opened().append(case_rows(2011, *HERE), year=year)


@pytest.mark.parametrize(
    ("reason", "person_ids", "people", "events"),
    [
        ("person_missing", [BEN, DAN], (ANNA, CLEO), ()),
        ("person_missing", [EVA], HERE, [enters(EVA, 2011)]),
        ("person_unannounced", [EVA], (*HERE, EVA), ()),
        ("bad_event", [BEN], HERE, [leaves(BEN, 2012)]),
        ("bad_event", [EVA], (*HERE, EVA), [enters(EVA, 2010)]),
        (
            "bad_event",
            [BEN],
            (ANNA, CLEO, DAN),
            [leaves(BEN, 2011), leaves(BEN, 2011, Kind.EMIGRATION)],
        ),
        (
            "bad_event",
            [EVA],
            (*HERE, EVA),
            [enters(EVA, 2011), enters(EVA, 2011, Kind.BIRTH)],
        ),
        ("bad_event", [BEN], HERE, [enters(BEN, 2011)]),
        ("bad_event", [EVA], HERE, [leaves(EVA, 2011)]),
        ("bad_event", [BEN], HERE, [FlowEvent(BEN, 2011, Kind.DEATH, None)]),
        ("bad_event", [BEN], HERE, [of_another_kind(leaves(BEN, 2011))]),
        ("bad_event", [], HERE, ["died"]),
        ("bad_event", [], HERE, [with_a_length_of_time("person_id")]),
        ("bad_event", [], HERE, [with_a_length_of_time("year")]),
        ("bad_event", [], HERE, [with_a_length_of_time("weight")]),
        ("bad_event", [], HERE, None),
        ("weight_changed", [BEN], HERE, [leaves(BEN, 2011, weight=9.0)]),
        (
            "weight_changed",
            [EVA],
            (*HERE, EVA),
            [enters(EVA, 2011, weight=9.0)],
        ),
        (
            "weight_changed",
            [GUS],
            HERE,
            [enters(GUS, 2011), leaves(GUS, 2011, weight=9.0)],
        ),
    ],
)
def test_people_and_events_that_do_not_fit_are_refused(
    reason, person_ids, people, events
):
    with expect(reason, person_ids):
        opened().append(case_rows(2011, *people), year=2011, events=events)


def test_a_row_of_another_year_names_its_own_person():
    rows = case_rows(2011, *HERE)
    rows.loc[1, "year"] = 2010
    with expect("bad_row", [BEN]):
        opened().append(rows, year=2011)


@pytest.mark.parametrize("age", [40, 42, 14, 0, 15])
def test_an_age_goes_up_by_one_a_year(age):
    """Everybody is 40 in 2010. A child's 0 mustn't hide an adult."""
    rows = case_rows(2011, *HERE)
    row = person_row(ANNA, 2011, (0.0,) * 4, age=age)
    rows = pd.concat([rows.iloc[1:], as_rows([row])])
    with expect("bad_row", [ANNA]):
        opened().append(rows, year=2011)
    with expect("bad_row", [ANNA]):
        opened().append(rows, year=2011, events=[leaves(ANNA, 2011)])


def test_somebody_born_in_the_year_is_0_and_an_immigrant_any_age():
    for kind, age, fits in (
        (Kind.BIRTH, 0, True),
        (Kind.BIRTH, 1, False),
        (Kind.BIRTH, 30, False),
        (Kind.SCHEDULED_ENTRY, 0, True),
        (Kind.SCHEDULED_ENTRY, 120, True),
    ):
        row = person_row(EVA, 2011, (0.0,) * 4, age=age)
        rows = pd.concat([case_rows(2011, *HERE), as_rows([row])])
        events = [enters(EVA, 2011, kind)]
        if fits:
            history = opened().append(rows, year=2011, events=events)
            assert history.amount(EVA, 2011, "labor").value == 0.0
            continue
        with expect("bad_row", [EVA]):
            opened().append(rows, year=2011, events=events)


def test_a_changed_weight_in_a_row_is_refused():
    rows = case_rows(2011, *HERE)
    rows["weight"] = [1.0, 2.0, math.nextafter(3.0, 4.0), 4.0]
    with expect("weight_changed", [CLEO]):
        opened().append(rows, year=2011)


def test_nobody_comes_back():
    history = second_case()
    stayed = (ANNA, CLEO, DAN, FAY)
    for person in (BEN, EVA):
        with expect("person_returned", [person]):
            history.append(case_rows(2014, *stayed, person), year=2014)
        with expect("person_returned", [person]):
            history.append(
                case_rows(2014, *stayed),
                year=2014,
                events=[enters(person, 2014)],
            )
        with expect("bad_event", [person]):
            history.append(
                case_rows(2014, *stayed),
                year=2014,
                events=[leaves(person, 2014)],
            )


@pytest.mark.parametrize(
    "changes",
    [
        {"covered_least": -1.0},
        {"covered_least": 50_000.01},
        {"covered_most": math.inf},
        {"labor": math.nan},
        {"earnings_test": math.inf},
        {"labor_origin": "unknown", "labor_note": "source_missing"},
        {"labor_origin": "guessed"},
        {"labor_origin": None},
        {"labor_origin": "filled"},
        {"labor_origin": "filled", "labor_note": " "},
        {"labor_origin": np.array(["reported"])},
        {"labor_origin": np.array(["reported", "filled"])},
        {"labor_note": ""},
        {"labor_note": "\t"},
        {"labor_note": "\u200b"},
        {"labor_note": 7},
        {"labor_note": "\ud800"},
        {"labor": math.nan, "labor_origin": "unknown"},
        {
            "labor": math.nan,
            "labor_origin": "unknown",
            "labor_note": "died_in_year",
        },
        {
            "covered_least": math.nan,
            "covered_origin": "unknown",
            "covered_note": "coverage_unresolved",
        },
        {"age": -1},
        {"weight": -1.0},
        {"weight": math.nan},
        {"year": 2009},
        {"person_id": BEN},
    ],
)
def test_a_row_against_the_contract_is_refused(changes):
    row = person_row(ANNA, 2010, CASE_ONE[ANNA]) | changes
    rows = as_rows([row, person_row(BEN, 2010, CASE_ONE[BEN])])
    with expect("bad_row", [changes.get("person_id", ANNA)]):
        EarningsHistory.start(rows, run_id="invented")


def test_a_table_against_the_contract_is_refused():
    rows = case_rows(2010, *HERE)
    bad = [
        rows.drop(columns="covered_least"),
        rows.assign(pension=0.0),
        rows.astype({"person_id": "float64"}),
        rows.astype({"year": "Int64"}),
        rows.assign(labor=[1, 2, 3, 4]),
        rows.astype({"weight": "float32"}),
        rows.astype({"age": "float64"}),
        rows.assign(age=pd.array([40, None, 40, 40], dtype="Int64")),
        pd.concat([rows, rows["labor"]], axis=1),
        rows.iloc[:0],
        rows.to_dict("list"),
    ]
    for table in bad:
        with expect("bad_row"):
            EarningsHistory.start(table, run_id="invented")
    before = rows.assign(year=2009)
    with expect("bad_row", HERE):
        EarningsHistory.start(before, run_id="invented")
    for run_id in ("", "  ", None, 7, "\ud800"):
        with expect("bad_row"):
            EarningsHistory.start(rows, run_id=run_id)
    with expect("bad_row", HERE):
        opened().append(rows, year=2011)


@pytest.mark.parametrize(
    ("person", "year", "account", "person_ids"),
    [
        (99, 2010, "labor", [99]),
        ("1", 2010, "labor", []),
        (True, 2010, "labor", []),
        (ANNA, 2009, "labor", []),
        (ANNA, 2014, "labor", []),
        (ANNA, 2010.0, "labor", []),
        (ANNA, 2010, "wages", []),
        (ANNA, 2010, None, []),
        (ANNA, 2010, ["labor"], []),
        (ANNA, 2010, np.array(["labor"]), []),
        (ANNA, days(2010), "labor", []),
        (days(ANNA), 2010, "labor", []),
    ],
)
def test_a_question_outside_the_record_is_refused(
    person, year, account, person_ids
):
    history = second_case()
    with expect("not_recorded", person_ids):
        history.amount(person, year, account)


def test_a_text_that_is_not_the_records_own_is_refused():
    text = second_case().to_json()
    document = json.loads(text)
    first = document["years"][0]

    def dump(**changes):
        return json.dumps(
            document | changes, sort_keys=True, separators=(",", ":")
        )

    assert dump() == text
    less = {name: document[name] for name in document if name != "run_id"}
    bad = [
        dump(extra=1),
        json.dumps(less, sort_keys=True, separators=(",", ":")),
        dump(schema="another"),
        dump(columns=document["columns"][::-1]),
        dump(years=[]),
        dump(years=[first | {"extra": 1}]),
        dump(years=[first | {"rows": first["rows"][::-1]}]),
        dump(years=[first | {"events": [[ANNA, "birth"]]}]),
        dump(years=[first | {"rows": [first["rows"][0][:-1]]}]),
        json.dumps(document, indent=1),
        text.replace((50_000.0).hex(), "0xc350p0"),
        text.replace((50_000.0).hex(), "fifty"),
        text.replace("died_in_year", "emigrated_in_year"),
        text[:-1],
        text + "\n",
        "[]",
        "7",
        text.encode(),
        None,
    ]
    for wrong in bad:
        with expect("bad_text"):
            EarningsHistory.from_json(wrong)
    for digest in ("0" * 64, "", 7):
        with expect("bad_text"):
            EarningsHistory.from_json(text, expected_digest=digest)


def test_a_text_with_a_broken_rule_names_that_rule():
    text = second_case().to_json()
    document = json.loads(text)
    document["years"][1]["rows"][0][3] = (9.0).hex()
    changed = json.dumps(document, sort_keys=True, separators=(",", ":"))
    with expect("weight_changed", [ANNA]):
        EarningsHistory.from_json(changed)
    digest = second_case().digest
    with expect("bad_text"):
        EarningsHistory.from_json(changed, expected_digest=digest)


def test_a_text_that_cannot_be_read_shows_nobodys_number():
    """An event of person 98765 has no row to take a weight from."""
    document = json.loads(second_case().to_json())
    document["years"][1]["events"].append([98_765, "death"])
    changed = json.dumps(document, sort_keys=True, separators=(",", ":"))
    with pytest.raises(EarningsHistoryError) as caught:
        EarningsHistory.from_json(changed)
    assert caught.value.reason == "bad_text"
    told = "".join(traceback.format_exception(caught.value))
    assert "98765" not in told


def test_a_refusal_survives_a_trip_to_another_process():
    with pytest.raises(ValueError) as caught:
        opened().amount(99, 2010, "labor")
    again = pickle.loads(pickle.dumps(caught.value))
    assert type(again) is EarningsHistoryError
    assert (again.reason, again.person_ids) == ("not_recorded", (99,))
    assert str(again) == str(caught.value)


# The record itself


def test_nothing_outside_can_change_a_record():
    rows = case_rows(2010, *HERE)
    history = EarningsHistory.start(rows, run_id="invented")
    text = history.to_json()
    rows["labor"] = 0.0
    table = history.table()
    table["labor"] = 0.0
    table.loc[0, "labor_note"] = "changed"
    history.append(case_rows(2011, *HERE), year=2011)
    assert history.to_json() == text
    with pytest.raises(AttributeError):
        history.run_id = "another"


def test_the_table_gives_back_the_rows_and_the_digest_is_of_the_text():
    rows = case_rows(2010, *HERE)
    history = EarningsHistory.start(rows.iloc[::-1], run_id="invented")
    table = history.table()
    assert tuple(table.columns) == ROW_COLUMNS
    assert list(table["person_id"]) == list(HERE)
    assert list(table["covered_most"]) == list(rows["covered_most"])
    assert list(table["earnings_test_note"]) == [None] * 3 + [
        "earnings_test_unresolved"
    ]
    assert history.digest == sha256(history.to_json().encode()).hexdigest()
    again = EarningsHistory.start(table, run_id="invented")
    assert again.digest == history.digest
    assert opened("another").digest != history.digest


def test_numpy_numbers_and_any_kind_of_missing_text_are_taken():
    rows = case_rows(2010, *HERE).astype({"labor_note": "string"})
    rows["covered_note"] = math.nan
    history = EarningsHistory.start(rows, run_id="invented")
    assert history.digest == opened().digest
    year = np.int64(2011)
    history = history.append(case_rows(2011, *HERE), year=year)
    assert history.amount(np.int64(ANNA), year, "labor") == known(50_000.0)
    assert EarningsHistory.from_json(history.to_json()).last_year == 2011


def test_weights_of_zero_and_minus_zero_are_one_weight():
    nobody = -0.0
    history = opened().append(
        as_rows(
            [
                *case_rows(2011, *HERE).to_dict("records"),
                person_row(EVA, 2011, (None,) * 4, weight=nobody),
            ]
        ),
        year=2011,
        events=[enters(EVA, 2011, weight=0.0)],
    )
    history = history.append(
        case_rows(2012, *HERE),
        year=2012,
        events=[leaves(EVA, 2012, weight=nobody)],
    )
    text = history.to_json()
    assert EarningsHistory.from_json(text).to_json() == text


def test_amounts_of_zero_and_minus_zero_are_one_amount():
    """Python writes -1 times a loss of 0.0 as -0.0."""
    zero, minus = (
        EarningsHistory.start(
            as_rows([person_row(ANNA, 2010, (value,) * 4)]), run_id="invented"
        )
        for value in (0.0, -0.0)
    )
    assert minus.digest == zero.digest
    for amount in all_three(minus, ANNA, 2010):
        ends = (amount.value, amount.least, amount.most)
        assert [end.hex() for end in ends] == ["0x0.0p+0"] * 3


# Properties, on twenty invented populations


@dataclass
class Lives:
    """What was drawn, kept apart from anything the record says."""

    weight: dict
    entry: dict
    born: dict
    exit: dict
    frames: dict
    events: dict

    def here_at_the_end_of(self, year):
        return sorted(
            person
            for person in self.weight
            if (person not in self.entry or self.entry[person][0] <= year)
            and (person not in self.exit or self.exit[person][0] > year)
        )


def draw_amounts(rng):
    """Labor, least and most covered, and the earnings test, or unknown."""

    def one(low):
        pick = rng.random()
        if pick < 0.2:
            return None
        return 0.0 if pick < 0.35 else float(rng.uniform(low, 90_000.0))

    least = one(0.0)
    most = least
    if least is not None and rng.random() < 0.4:
        most = least + float(rng.uniform(0.0, 40_000.0))
    return one(-20_000.0), least, most, one(-20_000.0)


def draw_row(rng, person, year, weight, age):
    amounts = draw_amounts(rng) if age >= 15 else (0.0,) * 4
    paid_child = age < 15 and rng.random() < 0.1
    if paid_child:
        amounts = (None,) * 4
    row = person_row(person, year, amounts, weight=weight, age=age)
    if paid_child:
        row |= {f"{account}_note": "pay_before_15" for account in ACCOUNTS}
    for account in ACCOUNTS:
        if row[f"{account}_origin"] != "unknown":
            origin = ("reported", "projected", "filled")[rng.integers(3)]
            row[f"{account}_origin"] = origin
            if origin == "filled" or rng.random() < 0.2:
                row[f"{account}_note"] = f"assumption-{rng.integers(3)}"
    return row


def draw_lives(rng):
    people = [int(person) for person in rng.permutation(10_000)[:30]]
    lives = Lives({}, {}, {}, {}, {}, {year: [] for year in range(2010, 2031)})
    for place, person in enumerate(people):
        weight = float(rng.uniform(0.0, 4_000.0))
        lives.weight[person] = weight
        first = 2010
        if place and rng.random() < 0.6:
            first = int(rng.integers(2011, 2031))
            kind = (Kind.BIRTH, Kind.SCHEDULED_ENTRY)[rng.integers(2)]
            lives.entry[person] = (first, kind)
            lives.events[first].append(enters(person, first, kind, weight))
        born_here = lives.entry.get(person, (0, None))[1] is Kind.BIRTH
        age = 0 if born_here else int(rng.integers(0, 60))
        lives.born[person] = first - age
        if rng.random() < 0.6:
            last = int(rng.integers(max(first, 2011), 2031))
            kind = (Kind.DEATH, Kind.EMIGRATION)[rng.integers(2)]
            lives.exit[person] = (last, kind)
            lives.events[last].append(leaves(person, last, kind, weight))
    for year in range(2010, 2031):
        given = lives.here_at_the_end_of(year) + [
            person
            for person, (last, _) in lives.exit.items()
            if last == year and rng.random() < 0.3
        ]
        rows = [
            draw_row(rng, p, year, lives.weight[p], year - lives.born[p])
            for p in given
        ]
        lives.frames[year] = as_rows(
            [rows[i] for i in rng.permutation(len(rows))]
        )
    return lives


def follow(lives, until=2030, history=None):
    if history is None:
        history = EarningsHistory.start(lives.frames[2010], run_id="invented")
    for year in range(history.last_year + 1, until + 1):
        history = history.append(
            lives.frames[year], year=year, events=lives.events[year]
        )
    return history


@pytest.fixture(scope="module")
def twenty_lives():
    rng = np.random.default_rng(20261224)
    return [draw_lives(rng) for _ in range(20)]


def test_the_drawn_lives_hold_what_the_properties_need(twenty_lives):
    kinds = [
        event.kind
        for lives in twenty_lives
        for events in lives.events.values()
        for event in events
    ]
    assert set(kinds) == {
        Kind.BIRTH,
        Kind.SCHEDULED_ENTRY,
        Kind.DEATH,
        Kind.EMIGRATION,
    }
    transients = [
        person
        for lives in twenty_lives
        for person, (last, _) in lives.exit.items()
        if lives.entry.get(person, (None,))[0] == last
    ]
    assert transients
    amounts = pd.concat(twenty_lives[0].frames.values())["labor"].dropna()
    assert (amounts * 100 % 1 != 0).any()


def nobody_drew(lives, row):
    """Whether an odd year's projected pay is of somebody of 15, or is a 0
    that follows no pay that's known."""
    if row["year"] % 2 == 0 or row["labor_origin"] != "projected":
        return False
    if row["age"] <= 15:
        return row["age"] == 15
    before = lives.frames[row["year"] - 1]
    before = before[before["person_id"] == row["person_id"]]
    return row["labor"] == 0 and before["labor"].isna().all()


def test_a_saved_and_continued_run_gives_the_same_text(twenty_lives):
    rng = np.random.default_rng(1)
    repeats = {True: 0, False: 0}
    for lives in twenty_lives:
        stop = int(rng.integers(2010, 2030))
        stopped = follow(lives, until=stop)
        loaded = EarningsHistory.from_json(
            stopped.to_json(), expected_digest=stopped.digest
        )
        for year in range(2010, stop + 1):
            for row in lives.frames[year].to_dict("records"):
                undrawn = nobody_drew(lives, row)
                repeats[row["age"] == 15] += undrawn
                for account, (least, most) in ENDS.items():
                    told = loaded.amount(row["person_id"], year, account)
                    origin = row[f"{account}_origin"]
                    if undrawn and origin == "projected":
                        if row["age"] == 15 or row[least] == row[most] == 0:
                            origin = "unknown"
                    if origin == "unknown":
                        assert (told.least, told.most) == (None, None)
                        continue
                    assert told.least.hex() == row[least].hex()
                    assert told.most.hex() == row[most].hex()
        pd.testing.assert_frame_equal(
            loaded.table(), stopped.table(), check_exact=True
        )
        whole = follow(lives)
        assert follow(lives, history=loaded).to_json() == whole.to_json()
    assert min(repeats.values()) > 3


def test_the_order_of_rows_events_and_columns_changes_nothing(twenty_lives):
    rng = np.random.default_rng(2)
    for lives in twenty_lives:
        mixed = Lives(
            lives.weight, lives.entry, lives.born, lives.exit, {}, {}
        )
        for year, frame in lives.frames.items():
            order = rng.permutation(len(frame))
            columns = rng.permutation(frame.columns)
            mixed.frames[year] = frame.iloc[order][list(columns)]
            events = lives.events[year]
            mixed.events[year] = [
                events[i] for i in rng.permutation(len(events))
            ]
        ordered = follow(lives)
        assert follow(mixed).to_json() == ordered.to_json()
        pd.testing.assert_frame_equal(
            follow(mixed).counts(), ordered.counts(), check_exact=True
        )


def test_a_later_year_changes_no_earlier_row(twenty_lives):
    for lives in twenty_lives:
        history = follow(lives, until=2010)
        for year in range(2011, 2031):
            before, text = history.table(), history.to_json()
            later = follow(lives, until=year, history=history)
            after = later.table()
            pd.testing.assert_frame_equal(
                after[after["year"] < year], before, check_exact=True
            )
            assert history.to_json() == text
            history = later


# Independent comparisons


def test_the_people_agree_with_the_projection_accounts(twenty_lives):
    for lives in twenty_lives:
        history = follow(lives)
        table = history.table()
        counted = history.counts().groupby(["year", "account"])["people"].sum()

        def stock(year, lives=lives):
            people = lives.here_at_the_end_of(year)
            return pd.DataFrame(
                {
                    "person_id": np.array(people, dtype=np.int64),
                    "year": np.full(len(people), year, dtype=np.int64),
                    "weight": [lives.weight[person] for person in people],
                }
            )

        for year in range(2011, 2031):
            closing = stock(year)
            events = [e.as_accounting_event() for e in lives.events[year]]
            account = reconcile_period(
                stock(year - 1),
                closing,
                opening_year=year - 1,
                closing_year=year,
                additions=[e for e in events if e.is_addition],
                exits=[e for e in events if not e.is_addition],
            )
            rows = table[table["year"] == year]
            people = [*closing["person_id"], *account.departed_person_ids]
            assert list(rows["person_id"]) == sorted(people)
            assert list(counted[year]) == [len(people)] * len(ACCOUNTS)
            weights = dict(zip(rows["person_id"], rows["weight"], strict=True))
            assert weights == {p: lives.weight[p] for p in people}


def test_labor_agrees_with_the_forward_earnings_history():
    rng = np.random.default_rng(3)
    identities = [PersonIdentity("int64", 10 * n) for n in range(40)]
    mapping = PersonIdentityMap.from_identities(identities)
    keys = np.array(mapping.map_rows(identities), dtype=np.int64)
    age = rng.integers(15, 80, 40)
    age[:3] = 15
    domain = rng.random(40) < 0.7
    pay = np.zeros(40)
    history = forward = None
    for year in range(2014, 2023):
        if year % 2 == 0:
            pay = rng.uniform(0.0, 90_000.0, 40) * (rng.random(40) < 0.8)
            pay = np.where(domain, pay, 0.0)
        frame = pd.DataFrame(
            {
                "person_id": keys,
                "year": np.full(40, year, dtype=np.int64),
                "age": age + (year - 2014),
                "weight": np.full(40, 2.5),
                "earnings": pay,
                "earnings_domain": domain,
            }
        ).iloc[rng.permutation(40)]
        if history is None:
            rows = labor_rows(frame, origin="reported")
            history = EarningsHistory.start(rows, run_id="invented")
            forward = ForwardEarningsHistory.start(
                mapping,
                frame,
                realization_id="invented",
                generator_digest="a" * 64,
                source_contract_digest="b" * 64,
                lineage_digest="c" * 64,
                unit="XTS",
                price_basis="nominal",
            )
        else:
            history = history.append(projected_rows(frame), year=year)
            forward = forward.append(frame, lineage_digest="c" * 64)
    assert len(forward.observations) == 40 * 9
    states = set()
    for seen in forward.observations:
        told = history.amount(seen.dynamics_person_key, seen.year, "labor")
        states.add(told.state)
        assert (told.value is None) == (seen.amount_hex is None)
        if seen.amount_hex is not None:
            assert told.value.hex() == seen.amount_hex
            assert told.state == seen.amount_state
    assert states == {"known_amount", "known_zero", "unknown"}
