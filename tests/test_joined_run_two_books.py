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
from joined_run.invented_opening import InventedOpening  # noqa: E402
from joined_run.second_book import compare_with_2024  # noqa: E402
from joined_run_invented.families import todays_law  # noqa: E402
from joined_run_invented.opening import Drawn  # noqa: E402

from populace_dynamics.from_2024.care import with_care  # noqa: E402
from populace_dynamics.from_2024.columns import as_table  # noqa: E402
from populace_dynamics.joined.lives_book import drawn_month  # noqa: E402
from populace_dynamics.joined.run_calendar import month_index  # noqa: E402
from populace_dynamics.joined.two_laws import Reform  # noqa: E402
from populace_dynamics.joined.yearly_table import (  # noqa: E402
    TABLES,
    roster_from_2024,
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
            role = "child" if age < 18 else "carer" if p.carer else "adult"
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
