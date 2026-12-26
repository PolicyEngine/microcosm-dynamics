"""Benefits in payment from 2024 to 2027, for invented people.

Every expected amount is worked out by hand, to the cent. December's
increases are 2, 3 and 5 percent, so an amount of 2024 is multiplied by 1.02
for 2025, by 1.0506 for 2026 and by 1.10313 for 2027.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.from_2024.in_payment import pay

KINDS = ("retirement", "disability", "survivors", "dependents")
RISE = {2024: 0.02, 2025: 0.03, 2026: 0.05}
YEARS = (2025, 2026, 2027)
NULLABLE = (
    "spouse_person_id",
    "partner_died_year",
    "late_spouse_person_id",
    "survivor_started_year",
    "care_child_person_id",
    "di_recovery_year",
    "di_conversion_year",
)
TEXT = (
    "marital_status",
    "survivor_outcome",
    "family_role",
    "worker_type",
    "claim_state",
)
#: The columns that ``pay`` may change.
WRITTEN = {
    *(f"monthly_{kind}" for kind in KINDS),
    "full_benefit",
    "claim_factor",
    "claim_state",
    "worker_type",
    "family_role",
    "care_child_person_id",
    "care_record",
    "survivor_outcome",
    "survivor_started_year",
    "partner_full_benefit",
}
REASONS = {
    "retirement": {"converted"},
    "disability": {"converted", "recovered"},
    "survivors": {
        "widowed",
        "kept",
        "own_ended",
        "care_ended",
        "reached_18",
        "no_child_under_16",
    },
    "dependents": {
        "worker_died",
        "worker_not_paid",
        "own_ended",
        "reached_18",
        "no_child_under_16",
    },
}


def person(
    number,
    born,
    *,
    home=1,
    spouse=None,
    ret=0.0,
    dis=0.0,
    surv=0.0,
    dep=0.0,
    factor=1.0,
    role=None,
    child=None,
    **cells,
) -> dict:
    """Somebody's row of 2024. ``cells`` are further columns, as typed."""
    own = ret + dis
    if ret and dis:
        kind, full, factor = "two_worker_amounts", np.nan, np.nan
    else:
        kind = "retired_worker" if ret else "disabled_worker"
        full = own / factor
    row = {
        "person_id": number,
        "household_id": home,
        "year": 2024,
        "age": 2024 - born,
        "birth_year": born,
        "weight": 1.0,
        "marital_status": "married" if spouse else "never_married",
        "spouse_person_id": spouse,
        "partner_died_year": None,
        "late_spouse_person_id": None,
        "survivor_outcome": None,
        "survivor_started_year": None,
        "monthly_retirement": ret,
        "monthly_disability": dis,
        "monthly_survivors": surv,
        "monthly_dependents": dep,
        "family_role": role or ("adult" if surv + dep else "none"),
        "dependents_for_child": False,
        "care_child_person_id": child,
        "care_record": "partner" if child else None,
        "worker_type": kind if own else "none",
        "full_benefit": full if own else np.nan,
        "claim_factor": factor if own else np.nan,
        "claim_state": "paid" if own else "not_yet",
        "partner_full_benefit": np.nan,
        "reports_disability": False,
        "di_recovery_year": None,
        "di_conversion_year": None,
    }
    assert set(cells) <= set(row)
    return row | cells


@dataclass
class History:
    """The tables by year, the changes, and what ``pay`` asked for."""

    tables: dict = field(default_factory=dict)
    changes: dict = field(default_factory=dict)
    asked: list = field(default_factory=list)
    questions: list = field(default_factory=list)
    rises: list = field(default_factory=list)

    def cell(self, number, year, column):
        return self.tables[year].set_index("person_id").at[number, column]

    def paid(self, number, year) -> dict:
        """The amounts that aren't zero, by kind."""
        amounts = {k: self.cell(number, year, f"monthly_{k}") for k in KINDS}
        return {kind: x for kind, x in amounts.items() if x != 0}

    def why(self, number, year) -> dict:
        """The reasons for the changes, by kind."""
        rows = self.changes[year]
        rows = rows[rows["person_id"] == number]
        return dict(zip(rows["kind"], rows["reason"], strict=True))


def cents(**amounts):
    return pytest.approx(amounts, abs=0.0051)


def copy_records(table: pd.DataFrame) -> pd.DataFrame:
    full = table.set_index("person_id")["full_benefit"]
    spouse = table["spouse_person_id"].dropna().astype("int64")
    table.loc[spouse.index, "partner_full_benefit"] = spouse.map(full)
    return table


def run(
    people,
    *,
    dead=None,
    alone=None,
    recovers=None,
    converts=None,
    answers=(),
    text=None,
) -> History:
    """Take ``people`` to 2027 with every step but ``pay`` typed in.

    ``dead``, ``recovers`` and ``converts`` give the year by person, and
    ``alone`` the year in which a partner without a link dies. ``answers``
    holds what ``new_widow`` says by person and year, with None for the
    survivors' amount as it is. ``text`` is the type of the text columns, if
    it isn't to be the one that pandas picks.
    """
    history = History()

    def new_widow(row):
        asked = (row["person_id"], row["year"])
        history.asked.append(asked)
        history.questions.append(row)
        amount, outcome = answers[asked]
        return row["monthly_survivors"] if amount is None else amount, outcome

    def increase(year):
        history.rises.append(year)
        return RISE[year]

    def this_year(numbers, events):
        return numbers.isin(
            [n for n, y in (events or {}).items() if y == year]
        )

    table = pd.DataFrame(people).astype(dict.fromkeys(NULLABLE, "Int64"))
    if text:
        table = table.astype(dict.fromkeys(TEXT, text))
    history.tables[2024] = table = copy_records(table)
    for year in YEARS:
        table = table[~this_year(table["person_id"], dead)].copy()
        widowed = this_year(table["spouse_person_id"], dead)
        widowed |= this_year(table["person_id"], alone)
        table.loc[widowed, "late_spouse_person_id"] = table["spouse_person_id"]
        table.loc[widowed, "spouse_person_id"] = pd.NA
        table.loc[widowed, "partner_died_year"] = year
        table.loc[widowed, "marital_status"] = "widowed"
        table.loc[widowed, "survivor_outcome"] = "waiting"
        table["age"] += 1
        table["year"] = year
        for column, events in (
            ("di_recovery_year", recovers),
            ("di_conversion_year", converts),
        ):
            table.loc[this_year(table["person_id"], events), column] = year
        given = table.copy()
        after = pay(
            table,
            PeriodContext(year - 2025, year, 0, {}),
            None,
            increase=increase,
            new_widow=new_widow,
            changes=history.changes,
        )
        pd.testing.assert_frame_equal(table, given)
        others = [c for c in given if c not in WRITTEN]
        pd.testing.assert_frame_equal(after[others], given[others])
        assert list(after) == list(given)
        history.tables[year] = table = copy_records(after)
    return history


def check_every_amount(history: History) -> None:
    """Each amount is last year's raised, or has one row that explains it."""
    for year in YEARS:
        last = history.tables[year - 1].set_index("person_id")
        now = history.tables[year].set_index("person_id")
        up = 1 + RISE[year - 1]
        changes = history.changes[year]
        assert list(changes) == [
            "person_id",
            "year",
            "kind",
            "reason",
            "before",
            "after",
        ]
        assert changes["year"].eq(year).all()
        assert not changes.duplicated(["person_id", "kind"]).any()
        for kind in KINDS:
            want = last.loc[now.index, f"monthly_{kind}"] * up
            rows = changes[changes["kind"] == kind].set_index("person_id")
            assert set(rows["reason"]) <= REASONS[kind]
            assert (rows["before"] - want[rows.index]).abs().lt(1e-9).all()
            assert rows["before"].ne(rows["after"]).all()
            want[rows.index] = rows["after"]
            assert (now[f"monthly_{kind}"] - want).abs().lt(1e-9).all()
        linked = now["late_spouse_person_id"].notna()
        record = now.loc[linked, "partner_full_benefit"]
        want = last.loc[record.index, "partner_full_benefit"] * up
        pd.testing.assert_series_equal(record, want)


def check_states(history: History) -> None:
    """Roles, records and children in care agree with the amounts."""
    for table in history.tables.values():
        money = table[[f"monthly_{kind}" for kind in KINDS]]
        assert money.ge(0).all(axis=None)
        own = money.iloc[:, :2].sum(axis=1)
        others = money.iloc[:, 2:].sum(axis=1)
        assert own.gt(0).eq(table["claim_state"].eq("paid")).all()
        assert others.eq(0).eq(table["family_role"].eq("none")).all()
        has_child = table["care_child_person_id"].notna()
        assert has_child[table["family_role"].eq("carer")].all()
        assert has_child.eq(table["care_record"].notna()).all()
        known = table["full_benefit"].notna()
        product = table["full_benefit"] * table["claim_factor"]
        assert (product - own)[known].abs().lt(1e-6).all()
        assert not (known & own.eq(0)).any()


# The worked example. Each household is one line or two.

CARL, CORA, DORA, DIRK, FINN, FRANK, FAY = range(1, 8)
GAIL, GWEN, GUS, GABE, HUGO, HILDA, INES = range(8, 15)
JO, EDNA, EDGAR, LENA, LEO, WILMA, WALT = range(15, 22)

EXAMPLE = [
    person(CARL, 1959, home=1, spouse=CORA, dis=1500.0),
    person(CORA, 1962, home=1, spouse=CARL),
    person(DORA, 1963, home=2, spouse=DIRK, dis=900.0),
    person(DIRK, 1950, home=2, spouse=DORA, ret=1300.0),
    person(FINN, 2012, home=3, dep=400.0, role="child"),
    person(FRANK, 1975, home=3, spouse=FAY, dis=1600.0),
    person(
        FAY, 1977, home=3, spouse=FRANK, dep=400.0, role="carer", child=FINN
    ),
    person(GAIL, 1980, home=4, surv=900.0, role="carer", child=GWEN),
    person(GWEN, 2016, home=4, surv=900.0, role="child"),
    person(GUS, 2014, home=4, surv=900.0, role="child"),
    person(GABE, 2007, home=4, surv=900.0, role="child"),
    person(HUGO, 1934, home=5, spouse=HILDA, ret=2000.0),
    person(HILDA, 1958, home=5, spouse=HUGO),
    person(INES, 1948, home=6, dep=650.0, marital_status="married"),
    person(JO, 1945, home=7, ret=900.0, factor=0.9, surv=400.0),
    person(EDNA, 1962, home=8, spouse=EDGAR, ret=1100.0, factor=0.7),
    person(EDGAR, 1950, home=8, spouse=EDNA, ret=1300.0),
    person(LENA, 1969, home=9, surv=800.0, reports_disability=True),
    person(LEO, 2010, home=9),
    person(WILMA, 1966, home=10, spouse=WALT),
    person(WALT, 1950, home=10, spouse=WILMA, ret=1500.0),
]
EVENTS = {
    "dead": {DIRK: 2025, GWEN: 2025, EDGAR: 2025, WALT: 2025}
    | {HUGO: 2026, CARL: 2027},
    "alone": {INES: 2026},
    "recovers": {DORA: 2026, FRANK: 2026},
    "converts": {CARL: 2026},
    # A widow(er)'s benefit is cut by up to 28.5 percent, in proportion to
    # the months before full retirement age: 84 between 60 and 67.
    "answers": {
        # Dora's cut is on what is above her disability benefit of 918, and on
        # all of it once that has ended.
        (DORA, 2025): (408.0 * (1 - 0.285 * 60 / 84), "started"),
        (DORA, 2026): (1365.78 * (1 - 0.285 * 60 / 84), "started"),
        (EDNA, 2025): (None, "own_is_larger"),
        (EDNA, 2026): (1365.78 * (1 - 0.285 * 36 / 84) - 1155.66, "started"),
        (WILMA, 2025): (None, "waiting"),
        (WILMA, 2026): (1575.90 * (1 - 0.285), "started"),
        (HILDA, 2026): (2101.20, "started"),
        (INES, 2026): (None, "no_link"),
        (CORA, 2027): (1654.695 * (1 - 0.285 * 24 / 84), "started"),
    },
}
NOTHING = {}
PAID = {
    "Carl": (CARL, {"disability": 1530.0}, {"retirement": 1575.90}),
    "Cora": (CORA, NOTHING, NOTHING, {"survivors": 1519.96}),
    "Dora": (
        DORA,
        {"disability": 918.0, "survivors": 324.94},
        {"survivors": 1087.75},
        {"survivors": 1142.13},
    ),
    "Finn": (FINN, {"dependents": 408.0}, NOTHING, NOTHING),
    "Frank": (FRANK, {"disability": 1632.0}, NOTHING, NOTHING),
    "Fay": (FAY, {"dependents": 408.0}, NOTHING, NOTHING),
    "Gail": (
        GAIL,
        {"survivors": 918.0},
        {"survivors": 945.54},
        {"survivors": 992.82},
    ),
    "Gus": (
        GUS,
        {"survivors": 918.0},
        {"survivors": 945.54},
        {"survivors": 992.82},
    ),
    "Gabe": (GABE, NOTHING, NOTHING, NOTHING),
    "Hugo": (HUGO, {"retirement": 2040.0}),
    "Hilda": (
        HILDA,
        NOTHING,
        {"survivors": 2101.20},
        {"survivors": 2206.26},
    ),
    "Ines": (
        INES,
        {"dependents": 663.0},
        {"survivors": 682.89},
        {"survivors": 717.03},
    ),
    "Jo": (
        JO,
        {"retirement": 918.0, "survivors": 408.0},
        {"retirement": 945.54, "survivors": 420.24},
        {"retirement": 992.82, "survivors": 441.25},
    ),
    "Edna": (
        EDNA,
        {"retirement": 1122.0},
        {"retirement": 1155.66, "survivors": 43.30},
        {"retirement": 1213.44, "survivors": 45.46},
    ),
    "Lena": (
        LENA,
        {"survivors": 816.0},
        {"survivors": 840.48},
        {"survivors": 882.50},
    ),
    "Leo": (LEO, NOTHING, NOTHING, NOTHING),
    "Wilma": (
        WILMA,
        NOTHING,
        {"survivors": 1126.77},
        {"survivors": 1183.11},
    ),
}
WHY = {
    2025: {
        (DORA, "survivors"): "widowed",
        (GABE, "survivors"): "reached_18",
    },
    2026: {
        (CARL, "retirement"): "converted",
        (CARL, "disability"): "converted",
        (DORA, "disability"): "recovered",
        (DORA, "survivors"): "own_ended",
        (FINN, "dependents"): "worker_not_paid",
        (FRANK, "disability"): "recovered",
        (FAY, "dependents"): "worker_not_paid",
        (HILDA, "survivors"): "widowed",
        (INES, "dependents"): "worker_died",
        (INES, "survivors"): "kept",
        (EDNA, "survivors"): "widowed",
        (WILMA, "survivors"): "widowed",
    },
    2027: {(CORA, "survivors"): "widowed"},
}


@pytest.fixture(scope="module")
def example() -> History:
    return run(EXAMPLE, **EVENTS)


@pytest.mark.parametrize("name", PAID)
def test_worked_example(example, name):
    number, *expected = PAID[name]
    for year, amounts in zip(YEARS, expected, strict=False):
        assert example.paid(number, year) == cents(**amounts), year


def test_the_start_isnt_raised(example):
    assert example.paid(JO, 2024) == {"retirement": 900, "survivors": 400}
    assert example.rises == [2024, 2025, 2026]


def test_worked_example_reasons(example):
    for year in YEARS:
        rows = example.changes[year]
        found = zip(rows["person_id"], rows["kind"], strict=True)
        assert dict(zip(found, rows["reason"], strict=True)) == WHY[year]


def test_everybody_is_explained(example):
    check_every_amount(example)
    check_states(example)


def test_order_of_rows(example):
    turned = run(EXAMPLE[::-1], **EVENTS)
    for year in YEARS:
        numbers = turned.tables[year]["person_id"]
        assert numbers.is_monotonic_decreasing
        for number in numbers:
            assert turned.paid(number, year) == example.paid(number, year)
            assert turned.why(number, year) == example.why(number, year)


def test_carl_becomes_a_retired_worker(example):
    record = ["worker_type", "claim_state", "claim_factor", "full_benefit"]
    before, after = (
        [example.cell(CARL, year, column) for column in record]
        for year in (2025, 2026)
    )
    assert before[:3] == ["disabled_worker", "paid", 1.0]
    assert after[:3] == ["retired_worker", "paid", 1.0]
    assert after[3] == pytest.approx(1575.90)


@pytest.mark.parametrize("number", [DORA, FRANK])
def test_a_recovered_worker_has_no_record_left(example, number):
    assert example.cell(number, 2026, "worker_type") == "none"
    assert example.cell(number, 2026, "claim_state") == "not_yet"
    assert pd.isna(example.cell(number, 2026, "full_benefit"))
    assert pd.isna(example.cell(number, 2026, "claim_factor"))


def test_gail_cares_for_gus_after_gwen(example):
    for year in YEARS:
        assert example.cell(GAIL, year, "family_role") == "carer"
        assert example.cell(GAIL, year, "care_child_person_id") == GUS


def test_who_is_asked_and_when(example):
    assert sorted(example.asked) == sorted(EVENTS["answers"])


def test_the_question_has_this_years_amounts(example):
    """Edna and Wilma are asked about in 2025 and 2026."""
    for number, column, amounts in (
        (EDNA, "monthly_retirement", [1122.0, 1155.66]),
        (WILMA, "partner_full_benefit", [1530.0, 1575.90]),
    ):
        rows = [r for r in example.questions if r["person_id"] == number]
        assert [r[column] for r in rows] == pytest.approx(amounts)


@pytest.mark.parametrize(("born", "age"), [(1963, 62), (1966, 60), (1967, 60)])
def test_a_new_widows_benefit_when_her_own_ends(born, age):
    """It's worked out again with the cut of the start, not of today.

    Her husband died in 2025. If she was 60 or over then, that's the age at
    the start, and otherwise 60. Her own 900 end in 2027.
    """
    widow = person(
        1,
        born,
        dis=900.0,
        surv=300.0,
        marital_status="widowed",
        partner_died_year=2025,
        survivor_started_year=2025,
        survivor_outcome="started",
    )
    history = run(
        [widow], recovers={1: 2027}, answers={(1, 2027): (1100.0, "started")}
    )
    # 300 x 1.10313, and nothing of her own.
    (asked,) = history.questions
    assert asked["age"] == age
    assert asked["monthly_survivors"] == 0
    assert asked["monthly_disability"] == 0
    assert history.cell(1, 2027, "age") == 2027 - born
    assert history.paid(1, 2027) == cents(survivors=1100.0)
    assert history.why(1, 2027) == {
        "disability": "recovered",
        "survivors": "own_ended",
    }
    assert history.cell(1, 2027, "survivor_outcome") == "started"
    check_every_amount(history)


@pytest.mark.parametrize("born", [1967, 1970])
def test_a_widow_under_60_loses_it_with_her_own_benefit(born):
    """She is 59 or 56 in 2026, so her right to it was the disability.

    She waits again, and the question is about her as she is.
    """
    widow = person(
        1,
        born,
        dis=900.0,
        surv=300.0,
        marital_status="widowed",
        partner_died_year=2025,
        survivor_started_year=2025,
        survivor_outcome="started",
    )
    history = run(
        [widow],
        recovers={1: 2026},
        answers={(1, 2026): (None, "waiting"), (1, 2027): (None, "waiting")},
    )
    assert history.paid(1, 2025) == cents(disability=918.0, survivors=306.0)
    assert history.paid(1, 2026) == history.paid(1, 2027) == {}
    assert history.why(1, 2026) == {
        "disability": "recovered",
        "survivors": "own_ended",
    }
    assert [row["age"] for row in history.questions] == [
        2026 - born,
        2027 - born,
    ]
    assert history.cell(1, 2026, "survivor_outcome") == "waiting"
    check_every_amount(history)
    check_states(history)


def test_a_conversion_leaves_the_survivors_amount():
    """As the printed list says, which names the two other readings."""
    widow = person(
        1,
        1959,
        dis=900.0,
        surv=300.0,
        marital_status="widowed",
        partner_died_year=2025,
        survivor_started_year=2025,
        survivor_outcome="started",
    )
    history = run([widow], converts={1: 2026})
    assert history.paid(1, 2026) == cents(retirement=945.54, survivors=315.18)
    assert history.why(1, 2026) == {
        "retirement": "converted",
        "disability": "converted",
    }
    assert history.asked == []


@pytest.mark.parametrize(("child_born", "named"), [(2010, 3), (2009, None)])
def test_the_question_names_the_child_in_care(child_born, named):
    """The child is 15 or 16 in 2025, when her husband dies."""
    history = run(
        [
            person(1, 1965, spouse=2, dep=200.0, role="carer", child=3),
            person(2, 1950, spouse=1, ret=1400.0),
            person(3, child_born),
        ],
        dead={2: 2025},
        answers=defaultdict(lambda: (1000.0, "started")),
    )
    asked = history.questions[0]
    assert asked["year"] == 2025
    child = asked["care_child_person_id"]
    assert (None if pd.isna(child) else child) == named
    assert history.paid(1, 2025) == cents(survivors=1000.0)


def test_wilmas_late_husbands_record_is_raised(example):
    for year, full in zip(YEARS, (1530.0, 1575.90, 1654.695), strict=True):
        found = example.cell(WILMA, year, "partner_full_benefit")
        assert found == pytest.approx(full)


# One rule at a time.


def test_an_increase_in_percent_is_refused():
    people = pd.DataFrame([person(1, 1950, ret=100.0)])
    context = PeriodContext(0, 2025, 0, {})
    with pytest.raises(ValueError, match="COLA for 2024"):
        pay(
            people,
            context,
            None,
            increase=lambda year: 2.0,
            new_widow=None,
            changes={},
        )


def test_two_worker_amounts_become_one():
    """Conversion adds the amounts up; a recovery ends one of them.

    The wife's amount goes on, because he is still paid.
    """
    history = run(
        [
            person(1, 1959, home=1, ret=400.0, dis=900.0),
            person(2, 1970, home=2, spouse=3, ret=400.0, dis=900.0),
            person(3, 1960, home=2, spouse=2, dep=200.0),
            person(4, 2012, home=2, dep=200.0, role="child"),
        ],
        converts={1: 2026},
        recovers={2: 2026},
    )
    assert history.paid(1, 2026) == cents(retirement=1365.78)
    assert history.why(1, 2026) == {
        "retirement": "converted",
        "disability": "converted",
    }
    assert history.paid(2, 2026) == cents(retirement=420.24)
    for number in (1, 2):
        assert history.cell(number, 2026, "worker_type") == (
            "two_worker_amounts"
        )
        assert history.cell(number, 2026, "claim_state") == "paid"
    for number in (3, 4):
        assert history.paid(number, 2026) == cents(dependents=210.12)
    check_every_amount(history)


@pytest.mark.parametrize(
    ("born", "role", "dependents"),
    [
        (1963, "adult", 525.30),
        (1966, "adult", 525.30),
        (1967, "adult", 210.12),
        (1980, "carer", 525.30),
        (1980, "adult_child", 210.12),
    ],
)
def test_an_own_amount_that_ends_is_paid_on_the_other_record(
    born, role, dependents
):
    """200 on another record and 300 of her own, which end in 2026.

    An adult has to be 60 for it, a carer doesn't.
    """
    child = 3 if role == "carer" else None
    history = run(
        [
            person(1, born, dis=300.0, dep=200.0, role=role, child=child),
            person(2, 1950, ret=1200.0),
            person(3, 2015),
        ],
        recovers={1: 2026},
    )
    assert history.paid(1, 2026) == cents(dependents=dependents)
    why = {"disability": "recovered"}
    if dependents > 300:
        why["dependents"] = "own_ended"
    assert history.why(1, 2026) == why


@pytest.mark.parametrize("text", ["object", "str", "string"])
def test_a_missing_outcome_in_every_type_of_text(text):
    """She was never widowed, so she has no outcome: (200 + 300) x 1.0506."""
    history = run(
        [
            person(1, 1963, dis=300.0, dep=200.0),
            person(2, 1950, ret=1200.0),
        ],
        recovers={1: 2026},
        text=text,
    )
    assert history.paid(1, 2026) == cents(dependents=525.30)


def test_a_disabled_widow_of_55_who_recovers():
    """As the run's printed list says, what she gets as a widow goes on."""
    widow = person(1, 1971, dis=900.0, surv=300.0, reports_disability=True)
    history = run([widow], recovers={1: 2026})
    assert history.paid(1, 2026) == cents(survivors=315.18)
    assert history.paid(1, 2027) == cents(survivors=330.94)
    assert history.why(1, 2026) == {"disability": "recovered"}


def test_it_goes_to_the_survivors_amount_first():
    """An answer that changes nothing leaves the reason alone."""
    as_it_is = (None, "earlier_is_larger")
    history = run(
        [
            person(
                1,
                1963,
                dis=300.0,
                surv=150.0,
                dep=50.0,
                survivor_outcome=as_it_is[1],
            )
        ],
        recovers={1: 2026},
        answers={(1, year): as_it_is for year in YEARS},
    )
    assert history.paid(1, 2026) == cents(survivors=472.77, dependents=52.53)
    assert history.why(1, 2026) == {
        "disability": "recovered",
        "survivors": "own_ended",
    }


@pytest.mark.parametrize("disabled", [False, True])
def test_a_child_reaches_18(disabled):
    people = [
        person(
            1,
            2008,
            surv=100.0,
            dep=200.0,
            role="child",
            reports_disability=disabled,
        )
    ]
    history = run(people)
    assert history.paid(1, 2025) == cents(survivors=102.0, dependents=204.0)
    assert history.cell(1, 2025, "family_role") == "child"
    if disabled:
        amounts = cents(survivors=105.06, dependents=210.12)
        assert history.paid(1, 2026) == amounts
        assert history.why(1, 2026) == {}
        assert history.cell(1, 2027, "family_role") == "adult_child"
    else:
        assert history.paid(1, 2026) == {}
        assert history.why(1, 2026) == {
            "survivors": "reached_18",
            "dependents": "reached_18",
        }
        assert history.cell(1, 2026, "family_role") == "none"


def test_a_child_of_18_in_the_first_table_stops_in_2025():
    history = run([person(1, 2006, dep=200.0, role="child")])
    assert history.paid(1, 2025) == {}
    assert history.why(1, 2025) == {"dependents": "reached_18"}


@pytest.mark.parametrize("aunt", [{}, {"ret": 700.0}, {"dis": 700.0}])
def test_children_when_a_worker_at_home_recovers(aunt):
    """Their dependents' amounts end, unless somebody there is still paid.

    What they get after a parent's death goes on, and so does a child's
    amount in another household.
    """
    history = run(
        [
            person(1, 1975, dis=900.0),
            person(2, 2004, dep=200.0, role="adult_child"),
            person(3, 2015, surv=100.0, dep=200.0, role="child"),
            person(4, 1961, **aunt),
            person(5, 2015, home=2, dep=200.0, role="child"),
        ],
        recovers={1: 2026},
    )
    dependents = {"dependents": 210.12} if aunt else {}
    why = {} if aunt else {"dependents": "worker_not_paid"}
    assert history.paid(2, 2026) == cents(**dependents)
    assert history.paid(3, 2026) == cents(survivors=105.06, **dependents)
    assert history.paid(5, 2026) == cents(dependents=210.12)
    assert history.why(2, 2026) == history.why(3, 2026) == why


def test_an_adult_child_who_recovers():
    """Nobody else at home is paid."""
    history = run(
        [person(1, 1990, dis=300.0, dep=200.0, role="adult_child")],
        recovers={1: 2026},
    )
    assert history.paid(1, 2026) == {}
    assert history.why(1, 2026) == {
        "disability": "recovered",
        "dependents": "own_ended",
    }


@pytest.mark.parametrize(
    ("mother", "brother", "year"),
    [(700.0, 0.0, 2025), (700.0, 0.0, 2026), (0.0, 300.0, 2026)],
)
def test_a_child_whose_parent_died_is_paid_on(mother, brother, year):
    """The father dies in 2025, and somebody recovers then or later.

    The dead father's record still pays the child, 402(d)(1).
    """
    history = run(
        [
            person(1, 1975, spouse=2, dis=900.0),
            person(2, 1976, spouse=1, dis=mother),
            person(3, 2015, dep=200.0, role="child"),
            person(4, 1998, dis=brother),
        ],
        dead={1: 2025},
        recovers={2 if mother else 4: year},
        answers=defaultdict(lambda: (None, "waiting")),
    )
    for later, amount in zip(YEARS, (204.0, 210.12, 220.63), strict=True):
        assert history.paid(3, later) == cents(dependents=amount)
        assert history.why(3, later) == {}


@pytest.mark.parametrize(
    ("age", "kind", "disabled", "goes_on"),
    [
        (62, "dependents", False, True),
        (61, "dependents", True, False),
        (60, "survivors", False, True),
        (59, "survivors", False, False),
        (50, "survivors", True, True),
        (49, "survivors", True, False),
    ],
)
def test_a_carer_whose_only_child_reaches_16(age, kind, disabled, goes_on):
    """200 a month; the child is 15 in 2025 and 16 in 2026."""
    amount = {"surv" if kind == "survivors" else "dep": 200.0}
    carer = person(
        1,
        2026 - age,
        role="carer",
        child=2,
        reports_disability=disabled,
        **amount,
    )
    history = run([carer, person(2, 2010)])
    assert history.paid(1, 2025) == cents(**{kind: 204.0})
    assert history.cell(1, 2025, "care_child_person_id") == 2
    if goes_on:
        assert history.paid(1, 2026) == cents(**{kind: 210.12})
        assert history.why(1, 2026) == {}
    else:
        assert history.paid(1, 2026) == {}
        assert history.why(1, 2026) == {kind: "no_child_under_16"}
    role = "adult" if goes_on else "none"
    assert history.cell(1, 2026, "family_role") == role
    assert pd.isna(history.cell(1, 2026, "care_child_person_id"))


def test_lena_as_a_carer():
    """She is 57 and disabled in 2026, when her only child reaches 16."""
    people = [
        person(
            LENA,
            1969,
            surv=800.0,
            role="carer",
            child=LEO,
            reports_disability=True,
        ),
        person(LEO, 2010),
    ]
    history = run(people)
    for year, amount in zip(YEARS, (816.0, 840.48, 882.50), strict=True):
        assert history.paid(LENA, year) == cents(survivors=amount)
    assert history.cell(LENA, 2026, "family_role") == "adult"


def test_the_next_child_in_care():
    """At 16 the youngest under 16 at home follows, twins by number."""
    history = run(
        [
            person(1, 1980, surv=200.0, role="carer", child=2),
            person(2, 2010),
            person(3, 2011),
            person(5, 2013),
            person(4, 2013),
            person(6, 2020, home=2),
        ]
    )
    for year, child in zip(YEARS, (2, 4, 4), strict=True):
        assert history.cell(1, year, "care_child_person_id") == child
        assert history.why(1, year) == {}


def test_a_disabled_child_stays_in_care():
    child = person(2, 2010, reports_disability=True)
    history = run([person(1, 1980, surv=200.0, role="carer", child=2), child])
    assert history.paid(1, 2027) == cents(survivors=220.63)
    assert history.cell(1, 2027, "care_child_person_id") == 2


def test_an_unpaid_worker_isnt_an_ending():
    """The file can pay a wife and a child beside an unpaid husband.

    His disability benefit ended before the start.
    """
    history = run(
        [
            person(1, 1951, spouse=2, dep=500.0),
            person(2, 1960, spouse=1, di_recovery_year=2023),
            person(3, 2015, dep=100.0, role="child"),
        ]
    )
    assert history.paid(1, 2027) == cents(dependents=551.57)
    assert history.paid(3, 2027) == cents(dependents=110.31)
    assert all(rows.empty for rows in history.changes.values())


def test_both_partners_recover_in_one_year():
    """His end takes what hers had just added."""
    history = run(
        [
            person(1, 1960, spouse=2, dis=900.0),
            person(2, 1962, spouse=1, dis=300.0, dep=200.0),
        ],
        recovers={1: 2026, 2: 2026},
    )
    assert history.paid(2, 2026) == {}
    assert history.why(2, 2026) == {
        "disability": "recovered",
        "dependents": "worker_not_paid",
    }
    check_every_amount(history)


@pytest.mark.parametrize(
    ("born", "earlier", "answer", "survivors", "why"),
    [
        (1950, 0.0, (None, "own_is_larger"), 102.0, "kept"),
        (1965, 0.0, (None, "own_is_larger"), 102.0, "kept"),
        (1966, 0.0, (None, "waiting"), 0.0, None),
        (1950, 40.0, (None, "earlier_is_larger"), 102.0, "kept"),
        (1950, 0.0, (None, "partner_not_paid"), 102.0, "kept"),
        (1950, 0.0, (50.0, "started"), 102.0, "kept"),
        (1950, 0.0, (500.0, "started"), 500.0, "widowed"),
    ],
)
def test_nobody_falls_from_60_on(born, earlier, answer, survivors, why):
    """1,500 of her own and 100 on the record of a husband who dies in 2025."""
    history = run(
        [
            person(1, born, spouse=2, ret=1500.0, surv=earlier, dep=100.0),
            person(2, 1950, spouse=1, ret=1400.0),
        ],
        dead={2: 2025},
        answers=defaultdict(lambda: (None, answer[1]), {(1, 2025): answer}),
    )
    others = {"survivors": survivors} if survivors else {}
    assert history.paid(1, 2025) == cents(retirement=1530.0, **others)
    reasons = {"survivors": why} if why else {}
    assert history.why(1, 2025) == {"dependents": "worker_died"} | reasons
    assert history.cell(1, 2025, "survivor_outcome") == answer[1]
    role = "adult" if survivors else "none"
    assert history.cell(1, 2025, "family_role") == role
    check_every_amount(history)


def test_her_own_amount_and_her_husband_end_in_one_year():
    history = run(
        [person(1, 1963, dis=300.0, dep=200.0, marital_status="married")],
        alone={1: 2026},
        recovers={1: 2026},
        answers={(1, 2026): (None, "no_link")},
    )
    assert history.paid(1, 2026) == cents(survivors=525.30)
    assert history.why(1, 2026) == {
        "disability": "recovered",
        "dependents": "worker_died",
        "survivors": "kept",
    }


@pytest.mark.parametrize(
    ("answer", "survivors"),
    [((1000.0, "started"), 1000.0), ((None, "own_is_larger"), 204.0)],
)
def test_a_carer_with_a_widows_benefit_is_an_adult(answer, survivors):
    """She is 61, so she needs no child in care for it any more."""
    history = run(
        [
            person(1, 1964, spouse=2, dep=200.0, role="carer", child=3),
            person(2, 1950, spouse=1, ret=1400.0),
            person(3, 2015),
        ],
        dead={2: 2025},
        answers=defaultdict(lambda: (None, answer[1]), {(1, 2025): answer}),
    )
    assert history.paid(1, 2025) == cents(survivors=survivors)
    assert history.cell(1, 2025, "family_role") == "adult"
    # The child stays in care, whatever she is paid for.
    assert history.cell(1, 2027, "care_child_person_id") == 3
    assert history.cell(1, 2027, "care_record") == "partner"


@pytest.mark.parametrize("turned_16", [2025, 2026, None])
@pytest.mark.parametrize("age", [59, 60, 61])
def test_a_childs_16th_birthday_and_a_death_in_one_year(age, turned_16):
    """From 60 on a widow keeps her 200, with or without a child in care.

    So it doesn't matter whether the child is 16 in the year of the death, in
    the next one or not yet. At 59 the death ends them either way.
    """
    history = run(
        [
            person(1, 2025 - age, spouse=2, dep=200.0, role="carer", child=3),
            person(2, 1950, spouse=1, ret=1400.0),
            person(3, (turned_16 or 2030) - 16),
        ],
        dead={2: 2025},
        answers={(1, 2025): (None, "partner_not_paid")},
    )
    if age < 60:
        assert history.paid(1, 2025) == history.paid(1, 2026) == {}
        return
    assert history.paid(1, 2025) == cents(survivors=204.0)
    assert history.why(1, 2025) == {
        "dependents": "worker_died",
        "survivors": "kept",
    }
    assert history.paid(1, 2026) == cents(survivors=210.12)
    assert history.cell(1, 2026, "family_role") == "adult"


def test_an_answer_that_starts_nothing_leaves_a_carer():
    as_it_is = "earlier_is_larger"
    history = run(
        [
            person(
                1,
                1960,
                surv=200.0,
                role="carer",
                child=2,
                survivor_outcome=as_it_is,
            ),
            person(2, 2015),
        ],
        answers=defaultdict(lambda: (None, as_it_is)),
    )
    for year in YEARS:
        assert history.cell(1, year, "family_role") == "carer"
        assert history.cell(1, year, "care_child_person_id") == 2


@pytest.mark.parametrize(
    ("outcome", "again"),
    [
        ("waiting", True),
        ("own_is_larger", True),
        ("earlier_is_larger", True),
        ("started", False),
        ("partner_not_paid", False),
        ("no_full_benefit", False),
        ("no_link", False),
    ],
)
def test_which_outcomes_are_asked_again(outcome, again):
    widow = person(1, 1950, ret=500.0, survivor_outcome=outcome)
    history = run([widow], answers=defaultdict(lambda: (None, outcome)))
    assert history.asked == ([(1, year) for year in YEARS] if again else [])


def draw_people(rng, homes):
    """Homes of a couple and two children, with amounts and events drawn."""
    people = []
    events = {name: {} for name in ("dead", "alone", "recovers", "converts")}

    def money(chance):
        return float(rng.integers(100, 1500)) * (rng.random() < chance)

    for home in range(homes):
        he, she, older, younger = range(4 * home + 1, 4 * home + 5)
        children = {n: int(rng.integers(2006, 2020)) for n in (older, younger)}
        young = [n for n, born in children.items() if born > 2008]
        linked = rng.random() < 0.7
        for number, spouse in ((he, she), (she, he)):
            born = int(rng.integers(1955, 1985))
            other = {"surv": money(0.4), "dep": money(0.5)}
            paid = sum(other.values()) > 0
            carer = paid and born > 1962 and young
            people.append(
                person(
                    number,
                    born,
                    home=home,
                    spouse=spouse if linked else None,
                    dis=money(0.6),
                    role="carer" if carer else None,
                    child=max(young, key=children.get) if carer else None,
                    reports_disability=bool(rng.random() < 0.5),
                    **other,
                )
            )
            year = int(rng.choice(YEARS))
            if people[-1]["monthly_disability"]:
                kind = "converts" if born < 1961 else "recovers"
                events[kind][number] = year
            if not linked:
                events["alone"][number] = int(rng.choice(YEARS))
        for number, born in children.items():
            other = {"surv": money(0.4), "dep": money(0.5)}
            role = "child" if sum(other.values()) else None
            people.append(
                person(
                    number,
                    born,
                    home=home,
                    role=role,
                    reports_disability=bool(rng.random() < 0.3),
                    **other,
                )
            )
        for number in (he, she, older, younger):
            if rng.random() < 0.15:
                events["dead"][number] = int(rng.choice(YEARS))
    return people, events


def test_drawn_people_are_explained_in_any_order():
    rng = np.random.default_rng(3)
    people, events = draw_people(rng, 150)
    outcomes = ("started", "own_is_larger", "waiting", "no_link")
    events["answers"] = {
        (row["person_id"], year): (
            (900.0, "started") if pick == 0 else (None, outcomes[pick])
        )
        for row in people
        for year in YEARS
        for pick in [int(rng.integers(4))]
    }
    history = run(people, **events)
    check_every_amount(history)
    check_states(history)
    found = set(pd.concat(history.changes.values())["reason"])
    # No answer here goes by the care, so its end never moves an amount.
    assert found == set.union(*REASONS.values()) - {"care_ended"}
    mixed = run([people[i] for i in rng.permutation(len(people))], **events)
    for year in YEARS:
        pd.testing.assert_frame_equal(
            *(
                h.tables[year].sort_values("person_id", ignore_index=True)
                for h in (history, mixed)
            )
        )
