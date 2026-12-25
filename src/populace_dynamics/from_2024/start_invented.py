"""The first table of the projection from 2024, from invented people.

:func:`first_table` turns the people of the starting file, as its reader
gives them, and their benefits, as ``assemble_starting_stock`` gives them,
into the table of :mod:`~populace_dynamics.from_2024.columns`.
:func:`invented_start` does it for an invented file. Its people, claim ages
and single years of age above 79 are all made up.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

import numpy as np
import pandas as pd

from populace_dynamics.engine.di_entitlement import fra_attainment_year
from populace_dynamics.frame_start import columns as file_columns
from populace_dynamics.frame_start.invented import (
    SOURCE_YEARS,
    draw_invented_frame,
)
from populace_dynamics.frame_start.reader import (
    _build_households,
    _build_persons,
)
from populace_dynamics.from_2024.columns import AMOUNTS, CLAIM, as_table
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.starting_stock import AwardCounts
from populace_dynamics.starting_stock.assembly import (
    LimitCount,
    StartingStock,
    assemble_starting_stock,
)

__all__ = ["first_table", "invented_start", "person_table", "to_2024_level"]

START = 2024
#: What somebody may earn in a year without a cut, 42 U.S.C. 403(f)(8): before
#: the year of full retirement age, and in that year before the birthday. From
#: ``track_b/parameters/ret_v1.yaml``.
_EARNINGS_TEST = {
    2022: (19_560.0, 51_960.0),
    2023: (21_240.0, 56_520.0),
    2024: (22_320.0, 59_520.0),
}
#: The survey's marital codes. Whoever is separated, or whose spouse is
#: absent, is still married: 42 U.S.C. 402(b)(1) ends a spouse's benefit at
#: some divorces, never at a separation.
_STATUS = {
    **dict.fromkeys((1, 2, 3, 6), "married"),
    4: "widowed",
    5: "divorced",
    7: "never_married",
}
_NO_LINK = {
    1: "link_missing",
    2: "link_missing",
    3: "spouse_absent",
    6: "separated",
}
#: Made up: the awards by age at the claim, the same in every year, and the
#: shares of the single years of age behind the file's codes 80 and 85.
_AWARDS = {"62": 30, "63": 10, "64": 10}
_AWARDS |= {"65_before_fra": 5, "65_at_fra": 10, "65_after_fra": 2}
_AWARDS |= {"66_before_fra": 5, "66_at_fra": 10, "66_after_fra": 3}
_AWARDS |= {"67": 20, "68": 3, "69": 2, "70": 5}
_CLAIM_AGES = AwardCounts(lambda sex, year: _AWARDS)
_TOP_AGES = {
    80: dict.fromkeys(range(80, 85), 1),
    85: dict.fromkeys(range(85, 96), 1),
}


def person_table(tables: Mapping[str, np.ndarray]) -> pd.DataFrame:
    """The people as the file's reader builds them, without a file."""
    homes = _build_households(
        tables["household"], file_columns.REQUIRED_HOUSEHOLD_FIELDS
    )
    fields = file_columns.REQUIRED_PERSON_FIELDS
    return _build_persons(tables["person"], fields, homes, True)[0]


def to_2024_level(
    persons: pd.DataFrame, factors: Mapping[int, float]
) -> pd.DataFrame:
    """The people with their yearly benefits times their year's factor.

    ``factors`` holds, for each source year, the increases between it and
    2024, as ``cola_factor(rates, source_year, 2024)`` gives them. It has to
    come before ``assemble_starting_stock``, which takes the amounts for
    those of 2024 and works out the full benefits from them.
    """
    factor = persons["source_year"].map(dict(factors))
    if factor.isna().any():
        lacking = sorted(set(persons["source_year"][factor.isna()]))
        raise ValueError(f"no factor for amounts of the years {lacking}")
    yearly = [name.replace("monthly", "social_security") for name in AMOUNTS]
    return persons.assign(**{name: persons[name] * factor for name in yearly})


def _family_roles(table: pd.DataFrame) -> tuple[np.ndarray, pd.Series]:
    """By what right somebody is paid on another's record, and whose carer.

    The file doesn't say it, so this is the first that fits. A child is under
    18, or 18 and not disabled, and so taken for a pupil, 42 U.S.C. 402(d)(1).
    Whoever never married can only be an adult child. An adult's benefit
    starts at 62 for a spouse, 402(b)(1), and for a survivor at 60, or at 50
    if disabled, 402(e)(1). Below that only the care of a child under 16 or
    disabled gives one, 402(s)(1); this looks for one under 16. Whom nothing
    fits is an adult.
    """
    age, survivors = table["age"], table["monthly_survivors"]
    disabled = table["reports_disability"]
    young = table[age < 16].sort_values(["age", "person_id"])
    youngest = young.drop_duplicates("household_id").set_index("household_id")
    child = table["household_id"].map(youngest["person_id"])
    survivor = (age >= 60) | ((age >= 50) & disabled)
    roles = {
        "none": survivors + table["monthly_dependents"] == 0,
        "child": (age < 18) | ((age == 18) & ~disabled),
        "adult_child": table["marital_status"] == "never_married",
        "adult": (age >= 62) | ((survivors > 0) & survivor),
        "carer": child.notna(),
    }
    role = np.select(list(roles.values()), list(roles), "adult")
    return role, child.where(role == "carer")


def _on_another_record(
    persons: pd.DataFrame, stock: pd.DataFrame
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Disability dollars paid on somebody else's record, and by what right.

    Three series: the survivors' and the dependents' amounts that they are,
    and the role, missing for everybody else. The stock's type
    ``disabled_on_another_record`` rests on the file's reasons: 5 is a
    surviving child, 6 a dependent child and 3 a widow(er). Whoever is a child
    by one reason and a widow(er) by the other is taken for a child.
    """
    theirs = stock["worker_type"] == "disabled_on_another_record"
    codes = persons[["cps_ss_reason_1", "cps_ss_reason_2"]]
    orphan, child = (codes.eq(code).any(axis=1) for code in (5, 6))
    amount = stock["monthly_disability"].where(theirs, 0.0)
    dependent = child & ~orphan
    role = pd.Series(
        np.where(orphan | child, "adult_child", "adult"), index=stock.index
    )
    return (
        amount.where(~dependent, 0.0),
        amount.where(dependent, 0.0),
        role.where(theirs),
    )


def first_table(
    persons: pd.DataFrame,
    stock: StartingStock,
    fra_months: Callable[[int], int],
) -> tuple[pd.DataFrame, int, Mapping[str, LimitCount]]:
    """The table of December 2024, the links it dropped, and the limits.

    The links are a number, and the limits are the counts of ``stock``. ``run``
    takes both, as ``links_dropped`` and ``stock_limits``.

    ``persons`` comes from the file's reader and ``stock`` from
    ``assemble_starting_stock`` with the same people in the same order. The
    reader links two people by their line numbers whatever their marital codes
    say, so a link is dropped unless both are married.

    A disability benefit becomes a retirement benefit at full retirement age,
    42 U.S.C. 402(a) and 423(a)(1), but the file can still call it a
    disability benefit. Whoever reached that age by 2024 (``fra_months``
    gives it by year of birth) starts as retired, with the year in
    ``di_conversion_year``. That doesn't hold for whoever is disabled and paid
    on somebody else's record, 402(d) to (f). Such an amount becomes a
    survivor's or a dependent's, and the person has no worker's record.

    A retired worker whose benefit the earnings test may have cut has the
    file's amount and neither a full benefit nor a claim factor. The year of
    the first payment has everybody's birthday in July.

    Partners' records are missing until ``copy_partners`` has run.
    """
    found = stock.persons
    if not found["person_id"].equals(persons["person_id"]):
        raise ValueError("the stock has other people or another order")
    code, age = persons["cps_marital_code"], found["single_year_age"]
    status = code.map(_STATUS)
    married = status == "married"
    both = married & found["spouse_person_id"].isin(
        persons.loc[married, "person_id"]
    )
    spouse = found["spouse_person_id"].where(both)
    dropped = found["spouse_person_id"].notna() & ~both

    reached = pd.Series(
        fra_attainment_year(found["birth_year"].to_numpy(), fra_months),
        index=found.index,
    )
    survivors, dependents, right = _on_another_record(persons, found)
    own_disability = found["monthly_disability"].where(right.isna(), 0.0)
    converted = (own_disability > 0) & (reached <= START)
    moved = own_disability.where(converted, 0.0)
    retirement = found["monthly_retirement"] + moved
    disability = own_disability - moved
    was_disabled = found["worker_type"] == "disabled_worker"
    cut = found["limit_earnings_test"]
    first_paid = found["birth_year"] + (found["claim_age_months"] + 6) // 12

    cells = persons[
        [
            "person_id",
            "household_id",
            "source_year",
            "support_clone_index",
            "source_person_id",
        ]
    ].assign(
        year=START,
        age=age,
        birth_year=found["birth_year"],
        sex=np.where(persons["is_female"], "female", "male"),
        weight=persons["person_weight"],
        earnings=(
            persons["employment_income"] + persons["self_employment_income"]
        ).clip(lower=0),
        marital_status=status,
        spouse_person_id=spouse,
        no_link_reason=code.map(_NO_LINK).where(married & ~both),
        monthly_retirement=retirement,
        monthly_disability=disability,
        monthly_survivors=found["monthly_survivors"] + survivors,
        monthly_dependents=found["monthly_dependents"] + dependents,
        worker_type=found["worker_type"]
        .mask(converted & was_disabled, "retired_worker")
        .mask(right.notna(), "none"),
        full_benefit=found["pia_in_payment_year"],
        claim_factor=found["claim_factor"].where(
            found["pia_in_payment_year"].notna()
        ),
        cut_by_earnings_test=cut,
        **{name: found[name] for name in CLAIM},
        first_paid_year=first_paid.clip(upper=START),
        claim_state=np.select(
            [retirement + disability > 0, age >= 70],
            ["paid", "never"],
            "not_yet",
        ),
        di_entitled=disability > 0,
        di_conversion_year=reached.where(converted),
        di_converted=False,
        di_event="opening",
        # A disability benefit on another's record shows a disability too,
        # and no other column does once its amount has moved.
        reports_disability=persons["is_disabled"].astype(bool) | right.notna(),
        two_benefits_possible=found["limit_two_reasons"],
    )
    role, child = _family_roles(cells)
    cells = cells.assign(
        family_role=right.fillna(pd.Series(role, index=cells.index)),
        care_child_person_id=child.where(right.isna()),
    )
    return as_table(cells), int(dropped.sum()) // 2, stock.limits


def invented_start(
    n_households: int, seed: int, params: SSAParameters
) -> tuple[pd.DataFrame, int, Mapping[str, LimitCount]]:
    """:func:`first_table` for an invented file with this many households.

    ``params`` gives the full retirement ages, the cuts for early claims and
    the yearly credit for late ones, which runs to 70 for everybody.
    The amounts of 2022 and 2023 stay as they are, as if somebody had raised
    them already. The increases before 2024 are zero here: they move only the
    full benefit at 62, which the table doesn't have.
    """
    persons = person_table(
        draw_invented_frame(
            n_households=n_households, seed=seed, benefit_reasons=True
        )
    )
    persons = to_2024_level(persons, dict.fromkeys(SOURCE_YEARS, 1.0))
    stock = assemble_starting_stock(
        persons,
        payment_year=START,
        cola_rates=dict.fromkeys(range(START - 100, START), 0.0),
        params=params,
        award_counts=_CLAIM_AGES,
        age_shares=lambda code, sex: _TOP_AGES[code],
        earnings_test_limits=_EARNINGS_TEST,
        seed=seed,
    )
    return first_table(persons, stock, params.fra_months)
