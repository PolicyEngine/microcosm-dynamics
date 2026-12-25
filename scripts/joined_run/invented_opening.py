"""One made-up start in December 2024 for two ways of working out benefits.

INVENTED DATA from end to end. Two programs start from the same made-up file.
``populace_dynamics.from_2024`` carries each person's monthly amounts forward
and knows no birth dates, careers or weddings. ``joined_run_invented`` makes up
a whole past and doesn't use the file's amounts. :func:`invented_opening` gives
both one table and one past, in the tables of
:mod:`populace_dynamics.joined.yearly_table`. Months are 12 x year + month - 1.

The file decides wherever it says something: who is married, who is paid, and
the pay of its own year. Everything else is made up, by the rules and the
hashes of ``joined_run_invented.opening``.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from numbers import Real

import numpy as np
import pandas as pd
from joined_run_invented.opening import (
    CLAIM_AGES,
    Drawn,
    career,
    claim_age,
    drawn_people,
    event_month,
    one_of,
    parents_at_home,
    person_table,
    word,
)

from populace_dynamics.frame_start.invented import draw_invented_frame
from populace_dynamics.from_2024.columns import CODES, COLUMNS
from populace_dynamics.from_2024.start_invented import invented_start
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    cohort_year,
    month_index,
    person_text,
    plain_int,
)
from populace_dynamics.joined.yearly_table import (
    STAGE_1,
    TABLES,
    check_rows,
    check_year,
    roster_from_2024,
)
from populace_dynamics.ss.params import SSAParameters

__all__ = [
    "CLAIMED_MONTH_UNKNOWN",
    "PAY_TO_2024_BY_WAGE_INDEX",
    "InventedOpening",
    "invented_opening",
    "later_pay",
    "merge_opening",
    "planned_age",
]

START = 2024
#: The drawn birth dates have a month only. Nobody gets the 1st, on which the
#: law's ages come a month earlier.
BIRTH_DAY = 2
#: The file pays the benefit for this month, so every award has come by then.
LAST_AWARD = month_index(START, 11)
#: The name of the rule that raises pay of an earlier year to 2024.
PAY_TO_2024_BY_WAGE_INDEX = "PAY_TO_2024_BY_WAGE_INDEX"
#: Why somebody has no pay from 2025 on: a retirement benefit in the file, so
#: a claim, which ends pay, but of a month that nobody knows.
CLAIMED_MONTH_UNKNOWN = "claimed_month_unknown"

# What ``left_out`` counts.
NO_LINKED_SPOUSE = "married, without a linked spouse"
NO_FORMER_SPOUSE = "divorced, without a former spouse"
NO_LATE_SPOUSE = "widowed, by a late spouse whom nobody knows"
NO_PARENTS = "under 18, parents unknown"
OTHERS_RECORD = "paid on somebody else's record"
YOUNG_PAY = "pay before 22, which the made-up past calls 0 in other years"
RAISED_PAY = "pay raised from an earlier year"
MOVED_AWARD = "first month of benefits moved to November 2024"
NO_CLAIM_MONTH = "claimed in a month that nobody knows, so past pay goes on"

#: What is read here from the first table. The roster takes more from it, and
#: ``roster_from_2024`` asks for that itself.
_READ = (
    "person_id",
    "household_id",
    "age",
    "birth_year",
    "sex",
    "weight",
    "earnings",
    "marital_status",
    "spouse_person_id",
    "monthly_retirement",
    "monthly_disability",
    "monthly_survivors",
    "monthly_dependents",
    "family_role",
    "worker_type",
    "first_paid_year",
    "di_entitled",
    "source_year",
)
_TEXT = ("object", "str", "string")


@dataclass(frozen=True)
class InventedOpening:
    """The start, in the tables of the joined run.

    ``first_table`` is a copy of what ``invented_start`` returned: its pay
    still has the dollars of the source year. ``left_out`` counts the people,
    with their weight, about whom the start doesn't say everything. For claims
    without a month, ``years`` adds up the years with pay from the one of 62
    on, because a known month could have ended that pay.
    """

    roster: pd.DataFrame
    first_table: pd.DataFrame
    links_dropped: int
    facts: pd.DataFrame
    marriages: pd.DataFrame
    past_pay: pd.DataFrame
    awards: pd.DataFrame
    left_out: pd.DataFrame


def invented_opening(
    households: int, seed: int, law: SSAParameters, *, plans_through: int
) -> InventedOpening:
    """The start for an invented file with this many households.

    Everybody who reaches 62 by the end of ``plans_through`` gets a plan for
    the claim.
    """
    households, seed = plain_int(households, "households"), _seed(seed)
    if households < 0:
        raise JoinedRunError("BAD_COUNT", "households are below 0")
    first_table, links_dropped = invented_start(households, seed, law)
    tables = draw_invented_frame(n_households=households, seed=seed)
    source = person_table(tables).set_index("person_id")["source_person_id"]
    return merge_opening(
        first_table,
        links_dropped,
        drawn_people(tables, seed),
        source,
        law=law,
        seed=seed,
        plans_through=plans_through,
    )


def merge_opening(
    first_table: pd.DataFrame,
    links_dropped: int,
    drawn: Iterable[Drawn],
    source_ids: Mapping[int, str] | pd.Series,
    *,
    law: SSAParameters,
    seed: int,
    plans_through: int,
) -> InventedOpening:
    """The start from what the two programs say about the same people.

    ``source_ids`` gives the file's own text for each ``person_id``. The order
    of the rows doesn't count, and no input is changed.
    """
    seed, links_dropped = _seed(seed), plain_int(links_dropped, "dropped")
    if links_dropped < 0:
        raise JoinedRunError("BAD_COUNT", "links dropped are below 0")
    plans_through = plain_int(plans_through, "plans_through")
    if plans_through < START:
        raise JoinedRunError(
            "PLANS_TOO_SHORT", f"plans through {plans_through}, before {START}"
        )
    first_table = first_table.copy()
    _check_first_table(first_table)
    drawn = _checked_drawn(drawn)
    source_ids = _checked_source_ids(source_ids)
    _same_people(first_table, drawn, source_ids)
    _check_links(drawn)
    drawn.sort(key=lambda person: person.number)
    rows = {row.person_id: row for row in first_table.itertuples(index=False)}
    pay = _pay_of_2024(rows, law)
    plans = {
        p.number: _claim_plan(p, rows[p.number], seed, plans_through)
        for p in drawn
    }
    _check_claim_years(rows, plans)
    no_month = [i for i, plan in plans.items() if plan == ("file", None)]
    raw_awards = {
        p.number: _award_month(p, seed)
        for p in drawn
        if rows[p.number].di_entitled
    }
    awards = {i: min(month, LAST_AWARD) for i, month in raw_awards.items()}
    marriages, no_former = _marriages(drawn, rows, seed)
    parents = parents_at_home(drawn)

    facts = []
    for p in drawn:
        plan, months = plans[p.number]
        birth = date(p.birth_year, p.born % 12 + 1, BIRTH_DAY)
        award = awards.get(p.number)
        award_year = None if award is None else award // 12
        pair = (*parents.get(p.number, ()), None, None)
        facts.append(
            {
                "person_id": p.number,
                "birth_month": birth.month,
                "birth_day": birth.day,
                "birth_date_drawn": True,
                "source_person_id": source_ids[p.number],
                "parent_person_id": pair[0],
                "second_parent_person_id": pair[1],
                "di_award_year": award_year,
                "di_award_age": (
                    None if award is None else award_year - p.birth_year
                ),
                "claim_plan": plan,
                "claim_age_months": months,
                "claim_at_fra": (
                    None
                    if months is None
                    else months == law.fra_months(cohort_year(birth))
                ),
                "earnings": pay[p.number],
            }
        )
    facts = _table("facts", facts)
    born = {p.number: p.birth_year for p in drawn}
    past_pay = [
        line
        for p in drawn
        for line in _past_pay(
            p,
            rows[p.number].source_year,
            pay[p.number],
            _stop(p, plans[p.number], awards.get(p.number)),
            seed,
        )
    ]

    people = rows.values()
    left_out = {
        NO_LINKED_SPOUSE: [
            r.person_id
            for r in people
            if r.marital_status == "married" and pd.isna(r.spouse_person_id)
        ],
        NO_FORMER_SPOUSE: no_former,
        NO_LATE_SPOUSE: [
            r.person_id for r in people if r.marital_status == "widowed"
        ],
        NO_PARENTS: [i for i, pair in parents.items() if not pair],
        OTHERS_RECORD: [
            r.person_id for r in people if r.family_role != "none"
        ],
        YOUNG_PAY: [
            r.person_id for r in people if r.age < 22 and r.earnings > 0
        ],
        RAISED_PAY: [
            r.person_id
            for r in people
            if r.source_year < START and r.earnings > 0
        ],
        MOVED_AWARD: [i for i in awards if awards[i] != raw_awards[i]],
        NO_CLAIM_MONTH: no_month,
    }
    years = sum(
        line["person_id"] in no_month
        and line["year"] >= born[line["person_id"]] + 62
        and line["labor"] > 0
        for line in past_pay
    )
    opening = InventedOpening(
        roster=roster_from_2024(first_table, facts),
        first_table=first_table,
        links_dropped=links_dropped,
        facts=facts,
        marriages=_table("marriages", marriages),
        past_pay=_table("past_pay", past_pay),
        awards=_table(
            "awards",
            [
                {"person_id": person, "award_month": month}
                for person, month in awards.items()
            ],
        ),
        left_out=_count(
            left_out,
            {i: r.weight for i, r in rows.items()},
            {NO_CLAIM_MONTH: years},
        ),
    )
    check_year(opening.roster, START, groups=STAGE_1)
    for name in ("facts", "marriages", "past_pay", "awards"):
        check_rows(name, getattr(opening, name))
    return opening


def later_pay(
    opening: InventedOpening, year: int, pay: Mapping[int, float]
) -> pd.DataFrame:
    """``pay`` for a year from 2025 on, as rows of ``past_pay``.

    Whoever has claimed in a month that nobody knows gets 0, with the reason
    :data:`CLAIMED_MONTH_UNKNOWN`. Everybody else keeps what the caller gives:
    a claim or an award with a known month is the caller's to look at, and so
    is somebody whom the start doesn't know, such as a child born later.
    """
    year = month_index(year, 1) // 12
    if year <= START:
        raise JoinedRunError("WRONG_YEAR", f"{year} is not after {START}")
    if not isinstance(pay, Mapping):
        raise JoinedRunError(
            "NOT_A_MAPPING",
            f"pay must be filed under the people, not a {type(pay).__name__}",
        )
    pay = dict(pay)
    wrong = sum(not _is_person(person) for person in pay)
    if wrong:
        raise JoinedRunError("NOT_A_PERSON", f"{wrong} people in {year}")
    for code, wrong in (
        ("EARNINGS_NOT_A_NUMBER", _is_no_number),
        ("EARNINGS_MISSING", lambda each: pd.isna(each) or each == math.inf),
        ("EARNINGS_NEGATIVE", lambda each: each < 0),
    ):
        people = sum(bool(wrong(each)) for each in pay.values())
        if people:
            raise JoinedRunError(code, f"{people} people in {year}")
    pay = {plain_int(i): float(dollars) for i, dollars in pay.items()}
    facts = opening.facts
    stopped = facts["claim_plan"].eq("file") & facts["claim_age_months"].isna()
    stopped = set(facts.loc[stopped, "person_id"])
    rows = [
        {
            "person_id": person,
            "year": year,
            "labor": 0.0 if person in stopped else dollars,
            "labor_origin": "projected",
            "labor_note": CLAIMED_MONTH_UNKNOWN if person in stopped else None,
        }
        for person, dollars in sorted(pay.items())
    ]
    table = _table("past_pay", rows)
    check_rows("past_pay", table)
    return table


def _table(name: str, rows: list[dict]) -> pd.DataFrame:
    """These rows as the joined run's table ``name``, in its types."""
    types = {
        column: "object" if kind.startswith("text") else kind
        for column, kind in TABLES[name].items()
    }
    return pd.DataFrame(rows, columns=list(types)).astype(types)


def _count(
    left_out: Mapping[str, Collection[int]],
    weights: Mapping[int, float],
    years: Mapping[str, int],
) -> pd.DataFrame:
    """The people of each line, the sum of their weights, and any years."""
    return pd.DataFrame(
        [
            {
                "what": what,
                "people": len(who),
                "weight": float(sum(weights[i] for i in sorted(who))),
                "years": years.get(what),
            }
            for what, who in left_out.items()
        ]
    ).astype({"years": "Int64"})


def _seed(seed: object) -> int:
    """The seed as Python's whole number: the hashes take its text."""
    return plain_int(seed, "seed")


def _is_person(value: object) -> bool:
    try:
        person_text(value)
    except JoinedRunError:
        return False
    return True


def _is_no_number(value: object) -> bool:
    """Whether it's something else than a number or a missing one.

    A ``numpy.float32`` counts as something else, as in ``exact_number``,
    because widening it changes its decimal.
    """
    if value is None or value is pd.NA or value is pd.NaT:
        return False
    if isinstance(value, (bool, np.timedelta64, np.float32, np.float16)):
        return True
    if not isinstance(value, (Real, Decimal)):
        return True
    try:
        float(value)
    except OverflowError:  # A whole number beyond every float.
        return True
    return False


def _refuse(code: str, faults: Mapping[str, int]) -> None:
    """Stop with ``code`` if a fault has people, and say how many."""
    found = [f"{what}: {n}" for what, n in faults.items() if n]
    if found:
        raise JoinedRunError(code, "; ".join(found))


def _check_first_table(table: pd.DataFrame) -> None:
    """Refuse a first table whose cells can't be read or don't agree.

    Its pay is left to ``check_year``, which sees it in the roster.
    """
    names = list(table.columns)
    kinds = dict(zip(names, map(str, table.dtypes), strict=True))
    wrong = [
        name
        for name in _READ
        if names.count(name) != 1
        or kinds[name]
        not in (_TEXT if COLUMNS[name] == "object" else (COLUMNS[name],))
    ]
    if wrong:
        raise JoinedRunError(
            "WRONG_COLUMNS",
            "missing, twice or of another type in the first table: "
            + ", ".join(wrong),
        )
    amounts = [name for name in _READ if name.startswith("monthly_")]
    _refuse(
        "AMOUNT_MISSING",
        {
            name: int((~(np.isfinite(table[name]) & (table[name] >= 0))).sum())
            for name in amounts
        },
    )
    # The roster has neither column, so ``check_year`` doesn't see them.
    _refuse(
        "BAD_WORD",
        {
            name: int((~table[name].isin(CODES[name])).sum())
            for name in ("worker_type", "family_role")
        },
    )
    retired, disabled, survivor, dependent = (
        table[name] > 0 for name in amounts
    )
    kind = table["worker_type"]
    fits = (
        (kind.eq("none") & ~retired & ~disabled)
        | (kind.eq("disabled_worker") & ~retired & disabled)
        | (kind.eq("two_worker_amounts") & (retired | disabled))
        | (
            kind.isin(["retired_worker", "retirement_before_62"])
            & retired
            & ~disabled
        )
    )
    alone = table["family_role"].eq("none")
    _refuse(
        "AMOUNTS_DISAGREE",
        {
            "worker_type": int((~fits).sum()),
            "di_entitled": int((table["di_entitled"] != disabled).sum()),
            "family_role": int((alone == (survivor | dependent)).sum()),
        },
    )
    early = kind.eq("retired_worker") & (START - table["birth_year"] < 62)
    _refuse("CLAIM_BEFORE_62", {"retired workers": int(early.sum())})


def _checked_drawn(drawn: Iterable[Drawn]) -> list[Drawn]:
    """The drawn people with Python's own numbers, or a refusal."""
    drawn = list(drawn)
    _refuse(
        "NOT_A_PERSON",
        {
            "number of the drawn": sum(
                not _is_person(p.number) for p in drawn
            ),
            "partner of the drawn": sum(
                p.partner is not None and not _is_person(p.partner)
                for p in drawn
            ),
        },
    )

    def is_whole(value: object) -> bool:
        try:
            plain_int(value)
        except JoinedRunError:
            return False
        return True

    _refuse(
        "BAD_DRAWN",
        {
            "home": sum(not is_whole(p.home) for p in drawn),
            "born": sum(not is_whole(p.born) for p in drawn),
            **{
                name: sum(
                    not isinstance(getattr(p, name), (bool, np.bool_))
                    for p in drawn
                )
                for name in ("retired", "disabled")
            },
        },
    )
    return [
        p._replace(
            number=plain_int(p.number),
            home=plain_int(p.home),
            born=plain_int(p.born),
            partner=None if p.partner is None else plain_int(p.partner),
        )
        for p in drawn
    ]


def _checked_source_ids(source_ids: Mapping | pd.Series) -> dict[int, str]:
    """The file's own text for each person, or a refusal."""
    items = list(source_ids.items())
    _refuse(
        "NOT_A_PERSON",
        {"with a source_person_id": sum(not _is_person(i) for i, _ in items)},
    )
    found = {plain_int(i): text for i, text in items}
    _refuse("OTHER_PEOPLE", {"with two source ids": len(items) - len(found)})
    _refuse(
        "SOURCE_ID_MISSING",
        {
            "people": sum(
                not isinstance(text, str) or not text.strip()
                for text in found.values()
            )
        },
    )
    return found


def _check_links(drawn: list[Drawn]) -> None:
    """Refuse links that don't join two people, and other homes than theirs.

    ``parents_at_home`` takes the two partnered adults of a home for a couple,
    so they have to be one. The names are those of ``check_year``.
    """
    by_number = {p.number: p for p in drawn}
    linked = [p for p in drawn if p.partner is not None]
    for code, wrong in (
        ("LINK_TO_SELF", lambda p: p.partner == p.number),
        ("LINK_TO_NOBODY", lambda p: p.partner not in by_number),
        (
            "ONE_SIDED_LINK",
            lambda p: by_number[p.partner].partner != p.number,
        ),
    ):
        _refuse(code, {"people": sum(wrong(p) for p in linked)})
    homes: dict[int, list[Drawn]] = {}
    for person in linked:
        if person.age >= 18:
            homes.setdefault(person.home, []).append(person)
    wrong = sum(
        len(members) != 2 or members[0].partner != members[1].number
        for members in homes.values()
    )
    _refuse("NOT_ONE_COUPLE_IN_A_HOME", {"homes": wrong})


def _same_people(
    first_table: pd.DataFrame, drawn: list[Drawn], source_ids: Mapping
) -> None:
    """Refuse two programs that don't speak of the same people."""
    names = [
        "sex",
        "weight",
        "birth_year",
        "household_id",
        "spouse_person_id",
    ]
    cells = first_table[["person_id", *names]].astype(
        {"spouse_person_id": "Int64"}
    )
    ours = {
        row[0]: (*row[1:5], None if pd.isna(row[5]) else int(row[5]))
        for row in cells.itertuples(index=False, name=None)
    }
    theirs = {
        p.number: (p.sex, p.weight, p.birth_year, p.home, p.partner)
        for p in drawn
    }
    both = ours.keys() & theirs.keys()
    differ = {
        "listed twice": len(cells) - len(ours) + len(drawn) - len(theirs),
        "only in the first table": len(ours.keys() - theirs.keys()),
        "only among the drawn": len(theirs.keys() - ours.keys()),
        "without a source_person_id": len(ours.keys() - source_ids.keys()),
        "only among the source ids": len(source_ids.keys() - ours.keys()),
    }
    # It would make somebody claim whom the first table doesn't pay.
    paid = first_table["monthly_retirement"] > 0
    paid = set(first_table.loc[paid, "person_id"])
    known = [p for p in drawn if p.number in both]
    differ["a retirement benefit among the drawn alone"] = sum(
        bool(p.retired) and p.number not in paid for p in known
    )
    # The reverse is right for a disability benefit that became a retirement
    # benefit: only the first table converts it.
    differ["a retirement benefit in the first table alone"] = sum(
        p.number in paid and not (p.retired or p.disabled) for p in known
    )
    disabled = set(first_table.loc[first_table["di_entitled"], "person_id"])
    differ["a disability benefit in one of the two alone"] = sum(
        bool(p.disabled) != (p.number in disabled)
        and not (p.disabled and p.number in paid)
        for p in known
    )
    for place, name in enumerate(names):
        differ[name] = sum(ours[i][place] != theirs[i][place] for i in both)
    _refuse("OTHER_PEOPLE", differ)


def _pay_of_2024(rows: Mapping, law: SSAParameters) -> dict[int, float]:
    """The file's pay in dollars of 2024, by the national wage index."""
    years = {int(row.source_year) for row in rows.values()}
    if max(years, default=START) > START:
        raise JoinedRunError(
            "SOURCE_YEAR_AFTER_START", f"pay of {max(years)}, after {START}"
        )
    earlier = years - {START}
    needed = earlier | {START} if earlier else set()
    missing = sorted(needed - law.nawi.keys())
    if missing:
        raise JoinedRunError("INDEX_MISSING", f"no wage index for {missing}")
    index = {year: law.nawi[year] for year in sorted(needed)}
    wrong = [
        year
        for year, level in index.items()
        if _is_no_number(level) or pd.isna(level) or not 0 < level < math.inf
    ]
    if wrong:
        raise JoinedRunError(
            "BAD_INDEX", f"the wage index isn't a number above 0 for {wrong}"
        )
    # Python's floats, because NumPy's narrow numbers round their ratio.
    index = {year: float(level) for year, level in index.items()}
    factors = {y: index[START] / index[y] for y in earlier} | {START: 1}
    return {
        person: float(row.earnings * factors[int(row.source_year)])
        for person, row in rows.items()
    }


def planned_age(seed: int, person: int) -> int:
    """The planned age of somebody under 62, by the shares of the ages."""
    left = word(seed, "claim plan", person) % sum(CLAIM_AGES.values())
    for age in sorted(CLAIM_AGES):
        if left < CLAIM_AGES[age]:
            return age
        left -= CLAIM_AGES[age]
    raise AssertionError("the shares sum to more than the remainder")


def _claim_plan(
    person: Drawn, row, seed: int, plans_through: int
) -> tuple[str | None, int | None]:
    """The word of the claim plan, and the claim's age in months.

    This is the only place that knows the month of a claim.
    """
    if row.worker_type == "retired_worker":
        return "file", 12 * claim_age(person, seed)
    if row.worker_type in ("two_worker_amounts", "retirement_before_62"):
        return "file", None
    if person.age >= 70 and row.worker_type == "none":
        return "never", None
    if person.age >= 62:
        return "drawn", 12 * claim_age(person, seed)
    if person.birth_year + 62 <= plans_through:
        return "drawn", 12 * planned_age(seed, person.number)
    return None, None


def _check_claim_years(rows: Mapping, plans: Mapping) -> None:
    """Refuse a claim in the file in another year than the first paid one.

    It also stops somebody whose disability benefit had become a retirement
    benefit by 2024: the table has no first paid year then.
    """
    differ = 0
    for person, (plan, months) in plans.items():
        if plan == "file" and months is not None:
            row = rows[person]
            year = row.birth_year + months // 12
            first = row.first_paid_year
            differ += bool(pd.isna(first) or first != year)
    if differ:
        raise JoinedRunError(
            "CLAIM_YEAR_DIFFERS",
            f"{differ} retired worker(s) with another first_paid_year than "
            "the year of the claim, or without one",
        )


def _award_month(person: Drawn, seed: int) -> int:
    """The first month of a disability benefit, as drawn."""
    number, year = person.number, START
    if person.age >= 26:
        low = person.birth_year + 26
        year = one_of(low, START, seed, "award year", number)
    return event_month(seed, "award", year, number)


def _marriages(
    drawn: list[Drawn], rows: Mapping, seed: int
) -> tuple[list[dict], list[int]]:
    """Both sides of each marriage, and the divorced without a former spouse.

    ``drawn`` is in the order of the numbers. The divorced of 30 or over are
    paired off by age, and one can be left over.
    """
    by_number = {p.number: p for p in drawn}
    found: list[dict] = []

    def marry(one: Drawn, other: Drawn, divorced: bool) -> None:
        pair = one.number, other.number
        last = START - 2
        low = min(max(one.birth_year, other.birth_year) + 19, last)
        year = one_of(low, last, seed, "wedding year", *pair)
        end = None
        if divorced:
            end_year = one_of(year + 1, START - 1, seed, "divorce year", *pair)
            end = event_month(seed, "divorce", end_year, *pair)
        cells = {
            "start_month": event_month(seed, "marriage", year, *pair),
            "end_month": end,
            "ended": "divorce" if divorced else "",
            "known": True,
        }
        for person, spouse in (pair, pair[::-1]):
            found.append(
                {"person_id": person, "spouse_person_id": spouse} | cells
            )

    for one in drawn:
        if one.partner is not None and one.number < one.partner:
            marry(one, by_number[one.partner], False)
    divorced = [
        p for p in drawn if rows[p.number].marital_status == "divorced"
    ]
    line = sorted(
        (p for p in divorced if p.age >= 30), key=lambda p: (p.born, p.number)
    )
    pairs = list(zip(line[::2], line[1::2], strict=False))
    for one, other in pairs:
        marry(one, other, True)
    paired = {p.number for pair in pairs for p in pair}
    return found, [p.number for p in divorced if p.number not in paired]


def _stop(
    person: Drawn, plan: tuple[str | None, int | None], award: int | None
) -> int:
    """The first year without made-up pay: that of the award or the claim.

    A claim in the file without a known month doesn't stop the pay before 2025,
    because nobody knows when to stop it. See :func:`later_pay`.
    """
    years = [START + 1]
    if award is not None:
        years.append(award // 12)
    if plan[0] == "file" and plan[1] is not None:
        years.append(person.birth_year + plan[1] // 12)
    return min(years)


def _past_pay(
    person: Drawn, source_year: int, pay: float, stop: int, seed: int
) -> list[dict]:
    """The pay of each year from the one of 15 to 2024.

    The file's own pay stands in 2024. Somebody under 15 has a row only if the
    file has pay.
    """
    number, born = person.number, person.birth_year
    lines = [
        (year, 0.0, "filled", "made up: no pay before 22")
        for year in range(born + 15, min(born + 22, START))
    ]
    for _, year, labor in career(seed, number, born, stop, START - 1):
        note = "made up: a career from 22 on"
        if year >= stop:
            note = "made up: no pay from the award or the claim on"
        lines.append((year, labor, "filled", note))
    if born + 15 <= START or pay > 0:
        note = None
        if source_year < START:
            note = f"{PAY_TO_2024_BY_WAGE_INDEX}: pay of {source_year}"
        lines.append((START, pay, "reported", note))
    return [
        {
            "person_id": number,
            "year": year,
            "labor": labor,
            "labor_origin": origin,
            "labor_note": note,
        }
        for year, labor, origin, note in lines
    ]
