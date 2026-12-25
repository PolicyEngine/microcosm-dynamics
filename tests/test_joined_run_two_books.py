"""Tests of the first joined run: one start, two books, two laws.

Everybody here is invented. A family by hand is a list of :func:`person`;
:func:`joined` takes it through the older book and the new one. The month of
a death or recovery is drawn from the seed and the person's number, so
:func:`number` looks for a number that gives the month that a case wants.
"""

from __future__ import annotations

import sys
from dataclasses import replace
from functools import partial
from itertools import count
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests" / "from_2024")]

from from_2024_figures import (  # noqa: E402
    InventedTables,
    listed_deaths,
    recovery_rates,
)
from joined_run import run  # noqa: E402
from joined_run.invented_opening import (  # noqa: E402
    InventedOpening,
    invented_opening,
)
from joined_run.second_book import (  # noqa: E402
    MAXIMUM_AND_OWN_BENEFIT,
    REASONS,
    compare_with_2024,
    require_amounts,
)
from joined_run_invented.families import todays_law  # noqa: E402
from joined_run_invented.opening import Drawn, drawn_people  # noqa: E402

from populace_dynamics.engine.di_entitlement_rates import (  # noqa: E402
    load_di_entitlement_rates,
)
from populace_dynamics.frame_start.invented import (  # noqa: E402
    draw_invented_frame,
)
from populace_dynamics.from_2024.care import with_care  # noqa: E402
from populace_dynamics.from_2024.columns import as_table  # noqa: E402
from populace_dynamics.from_2024.deaths import death_step  # noqa: E402
from populace_dynamics.from_2024.yearly_tables import (  # noqa: E402
    YearlyTables,
)
from populace_dynamics.joined.lives_book import drawn_month  # noqa: E402
from populace_dynamics.joined.run_calendar import (  # noqa: E402
    JoinedRunError,
    month_index,
)
from populace_dynamics.joined.two_laws import (  # noqa: E402
    Reform,
    compare_people,
    lower_increases,
)
from populace_dynamics.joined.yearly_table import (  # noqa: E402
    TABLES,
    roster_from_2024,
)

pytestmark = pytest.mark.filterwarnings(
    "ignore:.*expected deaths:RuntimeWarning"
)

LAW = todays_law()
#: Wages that never grow: bend points of 1,600 and 9,644, and 40,200 a year
#: from 22 on give an average of 3,350 and a full benefit of 2,000.
FLAT = replace(
    LAW,
    nawi={
        year: 9_779.44 if year == 1977 else 86_928.0
        for year in range(1951, 2061)
    },
)
SEED = 10
NONE = dict.fromkeys(range(1983, 2030), 0)
KINDS = ("retirement", "disability", "survivors", "dependents")
CODES = {"married": 1, "separated": 6, "divorced": 5, "widowed": 4}


# People by hand


def person(number, sex, born, status="never_married", **more):
    """One person; ``more`` has what isn't the usual case.

    Everybody is born on the 2nd. ``claim`` is the age in months of a claim
    in the file, ``plan`` that of a planned one or "never".
    """
    usual = {
        "home": number,
        "spouse": None,
        "weight": 1.0,
        **dict.fromkeys(KINDS, 0.0),
        "factor": 1.0,
        "claim": None,
        "award": None,
        "plan": None,
        "parents": (None, None),
        "wedding": (2000, 1),
        "former": None,
        "pay": 0.0,
        "carer": False,
        "reports_disability": False,
    }
    assert more.keys() <= usual.keys()
    given = {"number": number, "sex": sex, "born": born, "status": status}
    return SimpleNamespace(**(usual | given | more))


def first_table(people):
    """December 2024 in the form of the projection's own hand-made people."""
    rows = []
    for p in people:
        age, own = 2024 - p.born[0], p.retirement + p.disability
        role = "none"
        if p.survivors + p.dependents:
            role = "carer" if p.carer else "adult"
            if age < 18 or (age == 18 and not p.reports_disability):
                role = "child"
        rows.append(
            {
                "person_id": p.number,
                "household_id": p.home,
                "year": 2024,
                "age": age,
                "birth_year": p.born[0],
                "sex": p.sex,
                "weight": p.weight,
                "earnings": p.pay,
                "marital_status": (
                    "married" if p.status == "separated" else p.status
                ),
                "spouse_person_id": p.spouse,
                "no_link_reason": (
                    "separated" if p.status == "separated" else None
                ),
                **{f"monthly_{kind}": getattr(p, kind) for kind in KINDS},
                "family_role": role,
                "worker_type": (
                    "retired_worker"
                    if p.retirement
                    else "disabled_worker" if p.disability else "none"
                ),
                "full_benefit": own / p.factor if own else None,
                "claim_factor": p.factor if own else None,
                "first_paid_year": (
                    p.born[0] + p.claim // 12 if p.claim else None
                ),
                "claim_state": (
                    "paid" if own else "never" if age >= 70 else "not_yet"
                ),
                "di_entitled": p.disability > 0,
                "di_converted": False,
                "di_event": "opening",
                "reports_disability": p.reports_disability,
                "source_year": 2024,
                "two_benefits_possible": False,
                "support_clone_index": 0,
            }
        )
    return as_table(with_care(as_table(pd.DataFrame(rows))))


def table(name, rows):
    types = {
        column: "object" if kind.startswith("text") else kind
        for column, kind in TABLES[name].items()
    }
    return pd.DataFrame(rows, columns=list(types)).astype(types)


def start_of(people):
    """The start that the joined run takes, without its two programs."""
    facts, marriages, pay, awards = [], [], [], []
    for p in people:
        planned = p.claim or (p.plan if p.plan != "never" else None)
        plan = "file" if p.claim else "drawn" if planned else p.plan
        award = p.award and month_index(*p.award)
        facts.append(
            {
                "person_id": p.number,
                "birth_month": p.born[1],
                "birth_day": 2,
                "birth_date_drawn": True,
                "source_person_id": f"INV{p.number}",
                "parent_person_id": p.parents[0],
                "second_parent_person_id": p.parents[1],
                "di_award_year": p.award and p.award[0],
                "di_award_age": p.award and p.award[0] - p.born[0],
                "claim_plan": plan,
                "claim_age_months": planned,
                "claim_at_fra": planned
                and planned == LAW.fra_months(p.born[0]),
                "earnings": p.pay,
            }
        )
        if p.award:
            awards.append({"person_id": p.number, "award_month": award})
        cells = {"person_id": p.number, "known": True}
        if p.spouse:
            marriages.append(
                cells
                | {
                    "spouse_person_id": p.spouse,
                    "start_month": month_index(*p.wedding),
                    "ended": "",
                }
            )
        if p.former:
            other, wedding, divorce = p.former
            marriages.append(
                cells
                | {
                    "spouse_person_id": other,
                    "start_month": month_index(*wedding),
                    "end_month": month_index(*divorce),
                    "ended": "divorce",
                }
            )
        if p.pay:
            pay += [
                {
                    "person_id": p.number,
                    "year": year,
                    "labor": p.pay,
                    "labor_origin": "filled",
                }
                for year in range(p.born[0] + 22, 2025)
            ]
    first, facts = first_table(people), table("facts", facts)
    return InventedOpening(
        roster=roster_from_2024(first, facts),
        first_table=first,
        links_dropped=0,
        facts=facts,
        marriages=table("marriages", marriages),
        past_pay=table("past_pay", pay),
        awards=table("awards", awards),
        left_out=pd.DataFrame(
            {"what": [], "people": [], "weight": [], "years": []}
        ),
    )


def raw_of(people):
    """The same people as the raw invented file has them."""
    return [
        Drawn(
            number=p.number,
            home=p.home,
            sex=p.sex,
            weight=p.weight,
            born=month_index(*p.born),
            code=CODES.get(p.status, 7),
            partner=p.spouse,
            pay=p.pay,
            retired=p.retirement > 0,
            disabled=p.disability > 0,
            survivor=p.survivors > 0,
            dependent=p.dependents > 0,
        )
        for p in people
    ]


def number(kind, year, month, *, above=0, seed=SEED):
    """The next number whose event of this kind falls into the month."""
    want = month_index(year, month)
    return next(
        n for n in count(above + 1) if drawn_month(seed, kind, year, n) == want
    )


def figures(increases, deaths=None, women=(), men=()):
    """Deaths from a list, and recoveries by the age at the last year's end."""
    rates = recovery_rates(women=women, men=men)
    percents = {year: float(increases[year]) for year in (2024, 2025, 2026)}
    return run.Figures(
        tables=InventedTables(percents),
        di_rates=rates,
        death_step=partial(listed_deaths, deaths=deaths or {}),
    )


def joined(people, increases=NONE, *, law=LAW, deaths=None, **more):
    """Everything up to the comparison of the two books."""
    ages = {name: more.pop(name, ()) for name in ("women", "men")}
    options = {"seed": SEED, "last": 2027} | more
    lives = run.run_lives(
        start_of(people), law, figures(increases, deaths, **ages), **options
    )
    opening = run.open_money(lives, law, increases, 1)
    today = run.run_money(lives, opening, Reform("today", law, increases))
    return SimpleNamespace(
        lives=lives,
        opening=opening,
        today=today,
        raw=raw_of(people),
        compared=compare_with_2024(lives, opening, today),
    )


# Five people in payment


def test_five_people_in_payment():
    """The increases of 20 percent are a trap: the amounts hold them."""
    increases = NONE | {2023: 20, 2025: 5}
    done = joined(
        [
            person(
                1,
                "female",
                (1948, 5),
                retirement=1200.0,
                factor=0.8,
                claim=756,
            ),
            person(
                2, "male", (1952, 2), retirement=3000.0, factor=1.2, claim=822
            ),
            person(3, "female", (1946, 7), "widowed", survivors=1400.0),
            person(4, "male", (1978, 10), disability=1000.0, award=(2017, 3)),
            person(
                5,
                "female",
                (1961, 4),
                retirement=600.0,
                factor=0.75,
                claim=756,
            ),
        ],
        increases,
    )
    rows = done.today.payments
    due = rows[rows["benefit_month"] // 12 == 2025]["due_dimes"].sum()
    assert due == 867_600
    paid = rows.groupby("paid_year")["paid_cents"].sum() / 100
    assert paid.to_dict() == {2025: 86_400, 2026: 90_720, 2027: 90_720}
    assert len(done.compared) == 15
    assert done.compared["status"].eq("agrees").all()
    assert set(done.compared["reason"]) == {""}
    # The increase of December 2025 reaches the tables of 2026 and 2027.
    older = done.compared.groupby("year")["amount_2024"].sum()
    assert older.tolist() == pytest.approx([7_200, 7_560, 7_560])


# Twenty people without benefits


def test_twenty_people_die_from_a_list():
    ages = {15: 60, 16: 45, 19: 8, 20: 5}
    couples = [(1, 2), (3, 4), (5, 6), (7, 8), (9, 10), (11, 12), (17, 18)]
    people = []
    for one, other in couples:
        for me, you in ((one, other), (other, one)):
            sex = "male" if me % 2 else "female"
            people.append(person(me, sex, (1985, 3), "married", spouse=you))
    people += [
        person(13, "male", (1970, 3), "divorced"),
        person(14, "female", (1972, 3), "divorced"),
        person(15, "female", (1964, 3), "widowed", plan=840),
        person(16, "male", (1979, 3)),
        *(
            person(n, "female", (2024 - ages[n], 3), parents=(18, 17))
            for n in (19, 20)
        ),
    ]
    deaths = {2025: [4, 6], 2026: [1, 3, 9, 10, 11, 13, 16, 17]}
    done = joined(people, deaths=deaths)
    statuses = ("married", "widowed", "divorced", "never_married")
    found = {
        year: [
            len(table),
            *(int(table["marital_status"].eq(s).sum()) for s in statuses),
        ]
        for year, table in done.lives.projection.tables.items()
    }
    assert found == {
        2024: [20, 14, 1, 2, 3],
        2025: [18, 10, 3, 2, 3],
        2026: [10, 2, 5, 1, 2],
        2027: [10, 2, 5, 1, 2],
    }
    items, wrong, _ = run._people_add_up(done.lives)
    assert (items, wrong) == (6, 0)
    assert not len(done.today.payments)
    assert set(done.compared["status"]) == {"agrees"}


# One family for each difference, in November 2025


def man(number, **more):
    return person(number, "male", more.pop("born", (1950, 3)), **more)


def woman(number, **more):
    return person(number, "female", more.pop("born", (1953, 3)), **more)


def married(one, other, **more):
    one.status = other.status = "married"
    one.spouse, other.spouse = other.number, one.number
    one.home = other.home
    return [one, other]


def dies(month, people_of, year=2025):
    """The people around somebody who dies in this month, and the case."""
    dead = number("death", year, month, above=100)
    people = people_of(dead)
    return people, {"deaths": {year: [dead]}}, dead


def case(done, one, year=2025):
    rows = done.compared
    row = rows[(rows["year"] == year) & (rows["person_id"] == one)].iloc[0]
    older = None if pd.isna(row["amount_2024"]) else row["amount_2024"]
    return older, row["paid"], row["status"], row["reason"]


def rows_of(done, one, year=2025):
    """What somebody is due for November, by row, in dollars."""
    rows = done.today.payments
    rows = rows[rows["benefit_month"] == month_index(year, 11)]
    rows = rows[rows["person_id"] == one]
    return sorted((rows["paid_cents"] // 100).tolist())


def full(dollars, **more):
    """A retirement benefit from full retirement age on, for births before
    1955."""
    return {"retirement": float(dollars), "claim": 792} | more


@pytest.fixture(scope="module")
def young_widow():
    """He has 2,000 and dies in February; she, of October 1963, has nothing."""
    people, options, _ = dies(
        2,
        lambda he: married(
            man(he, **full(2_000)),
            woman(1, born=(1963, 10), plan=840),
        ),
    )
    return joined(people, law=FLAT, **options)


def test_a_new_widows_age_counts_in_months(young_widow):
    older, paid, status, reason = case(young_widow, 1)
    assert older == pytest.approx(1_592.857, abs=0.001)
    assert (paid, status) == (1_538, "explained")
    assert reason == "age_in_whole_years"
    row = young_widow.compared[young_widow.compared["person_id"] == 1].iloc[0]
    assert row["amount"] == pytest.approx(1_538.571, abs=0.001)
    # A year later the ages in months are the same, so are the reasons.
    assert case(young_widow, 1, 2027)[3] == "age_in_whole_years"


def with_paid(done, one, dollars):
    """The comparison if this person's rows for November 2025 paid so much."""
    rows = done.today.payments.copy()
    mine = (rows["benefit_month"] == month_index(2025, 11)) & (
        rows["person_id"] == one
    )
    *others, last = rows.index[mine]
    rows.loc[last, "paid_cents"] = (
        100 * dollars - rows.loc[others, "paid_cents"].sum()
    )
    today = replace(done.today, payments=rows)
    return compare_with_2024(done.lives, done.opening, today)


def test_a_reason_has_to_have_the_amount(young_widow):
    """The widow with 2,000: her reason holds, but gives 1,538.57."""
    require_amounts(young_widow.compared)
    compared = with_paid(young_widow, 1, 2_000)
    row = compared[compared["person_id"] == 1].iloc[0]
    assert row["reason"] == "age_in_whole_years"
    assert row["status"] == "unexplained"
    with pytest.raises(JoinedRunError) as caught:
        require_amounts(compared)
    assert caught.value.code == "DIFFERENCE_WITHOUT_AMOUNT"
    # A dollar more or less than 1,538 is too much, too.
    for dollars in (1_539, 1_537):
        with pytest.raises(JoinedRunError):
            require_amounts(with_paid(young_widow, 1, dollars))


def test_a_widow_keeps_her_own_300_and_the_limit_of_an_early_claim():
    """He claimed at 62, so 82.5 percent of 2,000 is the most she can have."""
    people, options, _ = dies(
        6,
        lambda he: married(
            man(he, retirement=1_500.0, factor=0.75, claim=744),
            woman(1, **full(300)),
        ),
    )
    done = joined(people, law=FLAT, **options)
    assert case(done, 1) == (pytest.approx(1_650), 1_650, "agrees", "")
    assert rows_of(done, 1) == [300, 1_350]
    compared = with_paid(done, 1, 2_000)
    with pytest.raises(JoinedRunError) as caught:
        require_amounts(compared)
    assert caught.value.code == "DIFFERENCE_WITHOUT_AMOUNT"


@pytest.mark.parametrize(
    ("month", "paid", "status", "reason"),
    [(9, 1_600, "explained", "recovery"), (8, 0, "agrees", "")],
)
def test_a_recovery_pays_two_more_months(month, paid, status, reason):
    one = number("recovery", 2025, month)
    disabled = man(
        one,
        born=(1975, 3),
        disability=1_600.0,
        award=(2015, 4),
        status="divorced",
    )
    done = joined([disabled], law=FLAT, men=[49])
    assert case(done, one) == (0, paid, status, reason)
    assert case(done, one, 2026) == (0, 0, "agrees", "")


def test_a_claim_after_2024_pays_him_and_his_wife():
    he = man(1, born=(1963, 9), pay=40_200.0, plan=744)
    she = woman(2, born=(1954, 3), plan="never")
    done = joined(married(he, she), law=FLAT)
    assert case(done, 1) == (0, 1_400, "explained", "claim_after_2024")
    assert case(done, 2) == (0, 1_000, "explained", "claim_after_2024")


def test_a_worker_who_never_claimed_leaves_a_benefit():
    people, options, _ = dies(
        7,
        lambda he: married(
            man(he, born=(1961, 6), pay=40_200.0, plan=840),
            woman(1, plan="never"),
        ),
    )
    done = joined(people, law=FLAT, **options)
    assert case(done, 1) == (0, 2_000, "explained", "worker_never_claimed")


def test_a_child_of_a_dead_worker_gets_the_larger_amount_alone():
    """25,200 a year are a full benefit of 1,600."""
    people, options, _ = dies(
        5,
        lambda he: [
            man(he, born=(1980, 3), pay=25_200.0, home=1),
            woman(
                1,
                born=(2014, 3),
                dependents=400.0,
                parents=(he, None),
            ),
        ],
    )
    done = joined(people, law=FLAT, **options)
    assert case(done, 1) == (400, 1_200, "explained", "child_of_a_dead_worker")


def test_a_former_wife_gets_what_lies_above_her_own():
    def pair(he):
        dates = ((1980, 1), (1992, 1))
        return [
            man(he, status="divorced", former=(1, *dates), **full(2_000)),
            woman(
                1,
                born=(1954, 3),
                status="divorced",
                former=(he, *dates),
                **full(500),
            ),
        ]

    people, options, _ = dies(5, pair)
    done = joined(people, law=FLAT, **options)
    assert case(done, 1) == (500, 2_000, "explained", "former_spouse")
    assert rows_of(done, 1) == [500, 1_500]


def test_a_death_in_december_still_pays_november():
    people, options, dead = dies(
        12,
        lambda he: married(
            man(he, **full(1_500)),
            woman(1, born=(1954, 3), **full(800)),
        ),
    )
    done = joined(people, law=FLAT, **options)
    assert case(done, dead) == (None, 1_500, "explained", "death_in_december")
    assert case(done, 1) == (1_500, 800, "explained", "death_in_december")
    # The dead of a December are compared beside the living.
    assert len(done.compared) == 4


def test_of_two_amounts_on_others_records_the_larger_is_paid():
    """An outside review found 1,900 in the older book: 1,200 and 700."""
    people, options, _ = dies(
        5,
        lambda he: married(
            man(he, **full(1_600)),
            woman(1, survivors=1_200.0, dependents=700.0, plan="never"),
        ),
    )
    done = joined(people, law=FLAT, **options)
    assert case(done, 1) == (1_600, 1_600, "agrees", "")
    older = done.lives.projection.tables[2025]
    older.loc[older["person_id"] == 1, "monthly_survivors"] = 1_900.0
    compared = compare_with_2024(done.lives, done.opening, done.today)
    with pytest.raises(JoinedRunError):
        require_amounts(compared)


def test_a_disabled_child_who_turns_18_gets_nothing_from_others():
    child = woman(1, born=(2007, 4), dependents=700.0, reports_disability=True)
    done = joined([child], law=FLAT)
    assert case(done, 1) == (700, 0, "explained", "adult_child")


@pytest.mark.parametrize("month", [11, 12])
def test_a_child_who_turns_18_in_december_is_paid_for_november(month):
    done = joined([woman(1, born=(2007, month), survivors=700.0)], law=FLAT)
    paid, reason = (700, "age_in_whole_years") if month == 12 else (0, "")
    status = "explained" if reason else "agrees"
    assert case(done, 1) == (0, paid, status, reason)


def test_a_carer_is_paid_until_the_child_is_16():
    """The older book looks for another child at home, paid or not."""
    people = [
        woman(
            1, born=(1980, 3), survivors=900.0, carer=True, status="widowed"
        ),
        man(2, born=(2009, 5), survivors=900.0, home=1),
        man(3, born=(2013, 5), home=1),
    ]
    done = joined(people, law=FLAT)
    # The child that a paid child leaves the care to comes first in 2025.
    assert case(done, 1) == (900, 0, "explained", "child_in_care")


def test_a_mother_and_her_child_share_the_family_maximum():
    """Three quarters of 2,000 are 1,500 each, and the maximum is 3,000."""
    people, options, _ = dies(
        4,
        lambda he: [
            *married(
                man(he, born=(1980, 3), pay=40_200.0),
                woman(1, born=(1982, 3)),
            ),
            woman(2, born=(2015, 3), parents=(1, he), home=1),
            woman(3, born=(2018, 3), parents=(1, he), home=1),
        ],
    )
    done = joined(people, law=FLAT, **options)
    found = {one: case(done, one) for one in (1, 2, 3)}
    assert {paid for _, paid, _, _ in found.values()} == {1_000}
    assert found[1][3] == "worker_never_claimed + child_in_care"
    assert found[2][3] == "child_of_a_dead_worker"
    assert {status for *_, status, _ in found.values()} == {"explained"}


def test_a_widow_with_a_child_in_care_gets_at_least_a_mothers_part():
    """She's 61 and two months, 70 months short of full age. The maximum of
    3,000 over 2,000 + 1,500 + 1,500 leaves the children 900 each and her
    1,200, cut to 915. As a mother she'd have 3,000 / 3 = 1,000."""
    people, options, _ = dies(
        7,
        lambda he: [
            *married(
                man(he, born=(1980, 3), pay=40_200.0),
                woman(1, born=(1964, 5), plan=840),
            ),
            woman(2, born=(2012, 3), parents=(1, he), home=1),
            woman(3, born=(2014, 3), parents=(1, he), home=1),
        ],
    )
    done = joined(people, law=FLAT, **options)
    assert [case(done, one)[1] for one in (1, 2, 3)] == [1_000, 900, 900]
    require_amounts(done.compared)


def test_a_maximum_beside_an_own_benefit_is_counted_and_not_compared():
    people, options, _ = dies(
        4,
        lambda he: [
            *married(
                man(he, born=(1955, 3), pay=40_200.0, plan=840),
                woman(1, born=(1954, 3), **full(300)),
            ),
            woman(2, born=(2010, 3), parents=(1, he), home=1),
            woman(3, born=(2012, 3), parents=(1, he), home=1),
        ],
    )
    done = joined(people, law=FLAT, **options)
    for one in (1, 2, 3):
        assert case(done, one)[2:] == ("not_compared", MAXIMUM_AND_OWN_BENEFIT)
    require_amounts(done.compared)


# Where the run stops: the smallest cases that no reason explains


def test_open_a_pupil_of_18_is_paid_for_ever():
    """The new book has no last month for the file's amount, and the older one
    ends it in the year after."""
    done = joined([woman(1, born=(2006, 7), survivors=900.0)], law=FLAT)
    assert case(done, 1) == (0, 900, "unexplained", "")


def test_open_late_credits_come_off_a_spouses_benefit():
    """Her full benefit is 900, with a year's credits 972. Half of his is
    1,000: the payment rules give her 28 on his record, and
    ``spousal_benefit``, by which the reason goes, gives 100."""
    he = man(1, **full(2_000))
    she = woman(2, born=(1958, 2), pay=12_000.0, plan=812)
    done = joined(married(he, she), law=FLAT)
    found = case(done, 2, 2026)
    assert found == (0, 1_000, "unexplained", "claim_after_2024")
    row = done.compared.query("person_id == 2 and year == 2026").iloc[0]
    assert row["amount"] == pytest.approx(1_072)


def test_open_the_older_book_guesses_a_childs_father():
    """He dies when she is 58. At 60 the older book gives her three quarters,
    because it takes the child in her care for his. The book of lives knows
    no parents, so the new one gives 71.5 percent."""
    people, options, _ = dies(
        3,
        lambda he: [
            *married(man(he, **full(2_000)), woman(1, born=(1967, 5))),
            woman(2, born=(2015, 3), dependents=400.0, home=1),
        ],
    )
    done = joined(people, law=FLAT, **options)
    assert case(done, 1, 2027) == (
        pytest.approx(1_500),
        1_430,
        "unexplained",
        "",
    )


# The made-up file, and what makes each check fail

PERCENTS = {year: 2.0 for year in range(1983, 2024)}
PERCENTS |= {2024: 2.5, 2025: 2.8, 2026: 3.6}


def published(law=LAW):
    tables, rates = YearlyTables.published(law), load_di_entitlement_rates()
    return run.Figures(
        tables, rates, partial(death_step, tables=tables, rates=rates)
    )


def lives_of(seed, start=None):
    start = start or invented_opening(60, seed, LAW, plans_through=2027)
    return run.run_lives(start, LAW, published(), seed=seed, last=2027)


def whole_run(seed, start=None):
    """60 homes under today's law, today's again and a lower one."""
    lives, today = lives_of(seed, start), Reform("today", LAW, PERCENTS)
    opening = run.open_money(lives, LAW, PERCENTS, 1)
    paid, again, lower = (
        run.run_money(lives, opening, reform)
        for reform in (
            today,
            Reform("again", LAW, PERCENTS),
            lower_increases(today, "lower", points=1, first=2025),
        )
    )
    raw = drawn_people(draw_invented_frame(n_households=60, seed=seed), seed)
    return {
        "lives": lives,
        "raw": raw,
        "today": paid,
        "again": again,
        "lower": lower,
        "compared": compare_with_2024(lives, opening, paid),
    }


@pytest.fixture(scope="module")
def sixty():
    return whole_run(3)


def failed(parts, **others):
    checks = run.check_run(**(parts | others))
    assert len(checks) == 10
    return set(checks.loc[~checks["passed"], "check"])


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_every_check_passes(seed, request):
    """And a death's month in the book is the one drawn from the seed."""
    if seed == 3:
        parts = request.getfixturevalue("sixty")
    else:
        parts = whole_run(seed)
    assert failed(parts) == set()
    people = parts["lives"].book.people
    dead = people[people["death_month"].notna()]
    assert len(dead)
    alone = dead.set_index("person_id")["death_month"]
    recovered = parts["lives"].book.events.query("kind == 'recovery'")
    for one, month in alone.drop(
        recovered["person_id"], errors="ignore"
    ).items():
        assert month == drawn_month(seed, "death", month // 12, one)
    explained = parts["compared"].query("status == 'explained'")
    for reasons in explained["reason"]:
        assert set(reasons.split(" + ")) <= set(REASONS)


def test_the_order_of_the_starts_rows_changes_no_byte(sixty):
    start = sixty["lives"].start
    frames = (
        "roster",
        "first_table",
        "facts",
        "marriages",
        "past_pay",
        "awards",
    )
    turned = replace(
        start,
        **{
            name: getattr(start, name)
            .sample(frac=1, random_state=9)
            .reset_index(drop=True)
            for name in frames
        },
    )
    lives = lives_of(3, turned)
    opening = run.open_money(lives, LAW, PERCENTS, 1)
    paid = run.run_money(lives, opening, sixty["today"].reform)
    for name in ("payments", "record_months", "rules_used", "person_money"):
        one, other = getattr(sixty["today"], name), getattr(paid, name)
        assert one.to_csv().encode() == other.to_csv().encode()
    compared = compare_with_2024(lives, opening, paid)
    assert compared.to_csv() == sixty["compared"].to_csv()
    assert lives.book.digest() == paid.book_digest


def test_the_size_of_a_portion_changes_no_byte(sixty, monkeypatch):
    """Groups are priced several at a time, and each by itself."""
    lives, today = sixty["lives"], sixty["today"]
    opening = run.open_money(lives, LAW, PERCENTS, 1)
    monkeypatch.setattr(run, "_GROUPS_AT_A_TIME", 7)
    paid = run.run_money(lives, opening, today.reform)
    for name in ("payments", "record_months", "rules_used", "person_money"):
        pd.testing.assert_frame_equal(
            getattr(today, name), getattr(paid, name)
        )


def test_the_comparison_has_everybody(sixty):
    lives, compared = sixty["lives"], sixty["compared"]
    deaths = lives.book.people["death_month"]
    for year in (2025, 2026, 2027):
        dead = int(deaths.eq(month_index(year, 12)).sum())
        rows = len(lives.projection.tables[year]) + dead
        assert int(compared["year"].eq(year).sum()) == rows
    assert deaths.isin([month_index(y, 12) for y in (2025, 2026, 2027)]).any()
    assert "differences_have_amounts" in failed(
        sixty, compared=compared.iloc[1:]
    )


def test_a_weight_1_more_is_another_start(sixty):
    raw = [
        p._replace(weight=p.weight + (n == 5))
        for n, p in enumerate(sixty["raw"])
    ]
    assert failed(sixty, raw=raw) == {"same_start"}
    lives = sixty["lives"]
    roster = lives.rosters[2024].copy()
    roster.loc[5, "weight"] += 1
    changed = replace(lives, rosters=lives.rosters | {2024: roster})
    assert "same_start" in failed(sixty, lives=changed)
    first = lives.start.first_table.copy()
    first.loc[5, "weight"] += 1
    changed = replace(lives, start=replace(lives.start, first_table=first))
    assert failed(sixty, lives=changed) == {"same_start"}


def test_somebody_gone_in_2026(sixty):
    lives = sixty["lives"]
    tables = lives.projection.tables
    gone = tables | {2026: tables[2026].iloc[1:]}
    changed = replace(lives, projection=lives.projection._replace(tables=gone))
    assert "people_add_up" in failed(sixty, lives=changed)


def test_another_birth_month_in_the_book(sixty):
    lives = sixty["lives"]
    people = lives.book.people.copy()
    people.loc[0, "birth_month"] = people.loc[0, "birth_month"] % 12 + 1
    changed = replace(lives, book=replace(lives.book, people=people))
    assert "book_gives_back" in failed(sixty, lives=changed)


def test_the_widow_with_2_000_fails_the_check(sixty, young_widow):
    assert failed(sixty) == set()
    items, wrong, detail = run._differences_have_amounts(
        young_widow.lives, with_paid(young_widow, 1, 2_000)
    )
    assert (items, wrong) == (3, 1)
    assert detail.startswith("DIFFERENCE_WITHOUT_AMOUNT")


def edited(money, rows, **cells):
    """A run in which these rows of the payments have other cells."""
    payments = money.payments.copy()
    for name, value in cells.items():
        payments.loc[rows, name] = value
    return replace(money, payments=payments)


def in_august(payments):
    """The rows of August 2026 of retired workers.

    One family may have an event in that month, so a test takes several."""
    rows = payments[
        (payments["benefit_month"] == month_index(2026, 8))
        & (payments["role"] == "retired_worker")
    ]
    return rows.index


def test_ten_dollars_more_in_one_august(sixty):
    today = sixty["today"]
    rows = in_august(today.payments)[:6]
    due = today.payments.loc[rows, "due_dimes"] + 100
    changed = edited(today, rows, due_dimes=due)
    items, wrong, _ = run._amounts_change_with_events(sixty["lives"], changed)
    assert wrong > 0
    # In the run itself the paid amounts would go up with it.
    cents = today.payments.loc[rows, "paid_cents"] + 1_000
    changed = edited(today, rows, due_dimes=due, paid_cents=cents)
    assert "amounts_change_with_events" in failed(sixty, today=changed)


def test_a_payment_to_the_dead(sixty):
    today, people = sixty["today"], sixty["lives"].book.people
    dead = people.dropna(subset=["death_month"]).set_index("person_id")
    rows = today.payments
    last = rows[rows["person_id"].isin(dead.index)].iloc[[-1]]
    month = int(dead.loc[last["person_id"].iloc[0], "death_month"])
    more = last.assign(benefit_month=month, paid_year=(month + 1) // 12)
    changed = replace(
        today, payments=pd.concat([rows, more], ignore_index=True)
    )
    assert "month_of_death" in failed(sixty, today=changed)


def test_one_row_less(sixty):
    today = sixty["today"]
    answered = today.payments["paid_cents"].fillna(0) > 0
    row = today.payments.index[answered][100]
    changed = replace(today, payments=today.payments.drop(index=row))
    assert "two_sums" in failed(sixty, today=changed)


def test_one_dime_under_todays_law_again(sixty):
    again = sixty["again"]
    row = again.payments["due_dimes"].dropna().index[50]
    due = again.payments.loc[row, "due_dimes"] + 1
    assert failed(sixty, again=edited(again, row, due_dimes=due)) == {
        "same_law_twice"
    }
    assert failed(sixty, again=sixty["today"]) == {"same_law_twice"}


def test_one_percent_off_one_row_of_the_lower_law(sixty):
    lower = sixty["lower"]
    rows = lower.payments
    of_2026 = rows["benefit_month"] == month_index(2026, 3)
    row = rows.index[of_2026 & (rows["due_dimes"] > 6_000)][0]
    due = int(rows.loc[row, "due_dimes"]) * 99 // 100
    changed = edited(lower, row, due_dimes=due)
    assert failed(sixty, lower=changed) == {"lower_increases"}
    # Neither is a run whose increases are today's.
    assert failed(sixty, lower=sixty["again"]) == {"lower_increases"}


def test_a_fifth_refused(sixty):
    today = sixty["today"]
    fifth = today.payments.index[::5]
    changed = edited(
        today, fifth, due_dimes=pd.NA, paid_cents=pd.NA, reason="made_up"
    )
    assert "refused_share" in failed(sixty, today=changed)


def test_the_second_law_needs_the_same_book(sixty):
    """A run of another seed has other deaths, so its book is another one."""
    other = lives_of(3)
    assert other.book.digest() == sixty["today"].book_digest
    people = other.book.people.copy()
    people.loc[0, "weight"] += 1
    changed = replace(other, book=replace(other.book, people=people))
    opening = run.open_money(changed, LAW, PERCENTS, 1)
    lower = run.run_money(changed, opening, sixty["lower"].reform)
    for one, two, book in (
        (sixty["today"], lower, other.book),
        (sixty["today"], sixty["lower"], changed.book),
    ):
        with pytest.raises(JoinedRunError) as caught:
            compare_people(one, two, book)
        assert caught.value.code == "OTHER_BOOK"


def test_pricing_that_changes_the_book_is_refused(sixty, monkeypatch):
    lives = lives_of(3)
    opening = run.open_money(lives, LAW, PERCENTS, 1)

    def spoils(year, weights):
        lives.book.people.loc[0, "weight"] = 1.5
        return run_payment_rows(year, weights)

    run_payment_rows = run.payment_rows
    monkeypatch.setattr(run, "payment_rows", spoils)
    with pytest.raises(JoinedRunError) as caught:
        run.run_money(lives, opening, sixty["today"].reform)
    assert caught.value.code == "BOOK_CHANGED"


# The program


def test_the_program_prints_its_heading_and_writes_tables(tmp_path, capsys):
    out = tmp_path / "tables"
    code = run.main(["--households", "20", "--seed", "1", "--out", str(out)])
    printed = capsys.readouterr().out
    assert code == 0
    assert printed.startswith("INVENTED DATA, NOT A RESULT\n")
    assert "All checks passed" in printed
    for text in (
        "No earnings test",
        "Nobody claims a worker's",
        'unknown_kind="retirement"',
        "months_paid_after_recovery=2",
        "tolerance=1 dollar",
        "everybody works, claims and dies as under today's law",
        "widowed, by a late spouse whom nobody knows",
    ):
        assert text in printed
    files = sorted(out.iterdir())
    assert len(files) == 10
    for file in files:
        text = file.read_text(encoding="utf-8")
        assert text.startswith("INVENTED DATA, NOT A RESULT\n")
    checks = pd.read_csv(out / "checks.csv", skiprows=2)
    assert checks["passed"].all()


def test_a_failed_check_ends_the_program_with_1(monkeypatch, capsys):
    monkeypatch.setattr(run, "MOST_REFUSED", -1)
    assert run.main(["--households", "20", "--seed", "1"]) == 1
    assert "Failed: refused_share" in capsys.readouterr().out


def test_open_the_larger_amount_is_chosen_once():
    """He claims in September 2025, with 1,000 for the others. His wife and
    their children would have 333 each, so child 4 keeps the file's 400.
    In May 2026 child 3 turns 16, and his wife's part ends. The new book then
    pays child 3 the whole 1,000 beside the 400, because it chose in the first
    month. By the larger amount of each month both children have 500."""
    people = [
        *married(
            man(1, born=(1963, 9), pay=40_200.0, plan=744),
            woman(2, born=(1980, 3)),
        ),
        man(3, born=(2010, 5), parents=(2, 1), home=2),
        man(4, born=(2009, 3), parents=(2, 1), home=2, dependents=400.0),
    ]
    done = joined(people, law=FLAT)
    assert case(done, 3) == (0, 500, "explained", "claim_after_2024")
    assert case(done, 3, 2026) == (0, 1_000, "unexplained", "claim_after_2024")
    assert case(done, 4, 2026) == (400, 400, "agrees", "")
