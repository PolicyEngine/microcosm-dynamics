"""The people with whom the yearly loop starts, and their past.

INVENTED DATA. ``draw_invented_frame`` makes up a table in the layout of the
model's starting frame, for the end of 2024: who lives with whom, and each
person's age, sex, pay and benefits of one year. The book of lives also needs
the past: births, weddings, awards, claims and careers. The rules for it are
made up here. The ten hand-written families that the loop can plan join in.

Every made-up choice takes its number from ``word``, a hash of the seed, the
kind of choice and the people's numbers, so the order of rows doesn't count.
The model's ``single_year_age`` and ``draw_claim_age`` have such a hash of
their own.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np
import pandas as pd
from joined_run_invented import families
from joined_run_invented.book import KEYS, TABLES, Lives, month, need
from joined_run_invented.dates import known

from populace_dynamics.frame_start import columns
from populace_dynamics.frame_start.invented import draw_invented_frame
from populace_dynamics.frame_start.reader import (
    _build_households,
    _build_persons,
)
from populace_dynamics.starting_stock.claim_age import (
    draw_claim_age,
    single_year_age,
)

#: The table is for the end of this year.
START = 2024
HOUSEHOLDS = 60
#: The late spouses' numbers start here, above the ten families' and below
#: the table's, whose people have numbers over 100,000.
FIRST_LATE = 201
#: The table gives 80 for 80 to 84 and 85 for 85 and over.
TOP_AGES = {80: range(80, 85), 85: range(85, 96)}
#: Chances in percent of a claim at each age, at the start and in the loop.
CLAIM_AGES = {
    62: 30,
    63: 10,
    64: 10,
    65: 10,
    66: 10,
    67: 20,
    68: 3,
    69: 2,
    70: 5,
}
#: ``A_MARITL`` for somebody without a partner. Other codes count as divorced:
#: 5, but also 6 for separated and 3 for a husband or wife who lives elsewhere.
WIDOWED, DIVORCED, NEVER_MARRIED = 4, 5, 7


def word(seed: int, kind: str, *numbers: int, year: int | None = None) -> int:
    """The first eight bytes of a sha256 as a number.

    The text is ``joined_run|seed|kind|year|numbers`` with the numbers in
    rising order, and without the year if the choice has none.
    """
    parts = ["joined_run", seed, kind, *([] if year is None else [int(year)])]
    parts += sorted(int(number) for number in numbers)
    text = "|".join(str(part) for part in parts)
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")


def share(
    seed: int, kind: str, *numbers: int, year: int | None = None
) -> float:
    """A number from 0 to 1."""
    return word(seed, kind, *numbers, year=year) / 2**64


def one_of(low: int, high: int, seed: int, kind: str, *numbers: int) -> int:
    """A whole number from ``low`` to ``high``, each equally likely."""
    need(low <= high, f"{kind}: nothing from {low} to {high}")
    return low + word(seed, kind, *numbers) % (high - low + 1)


def event_month(seed: int, kind: str, year: int, *numbers: int) -> int:
    """The month of an event of which only the year is known."""
    return month(year, 1 + word(seed, kind, *numbers, year=year) % 12)


def made_up_pay(seed: int, person: int, year: int) -> float:
    """0.2 to 1.4 times the wage index: the same share in every year."""
    level = 0.2 + 1.2 * share(seed, "pay", person)
    return float(round(level * families.wage_index(year)))


def make_book(rows: Mapping[str, list], last: int) -> Lives:
    """The book that covers the years up to ``last``."""
    tables = {
        name: pd.DataFrame(rows[name], columns=list(types))
        .astype(types)
        .sort_values(KEYS[name])
        .reset_index(drop=True)
        for name, types in TABLES.items()
    }
    return Lives(**tables, known_through=month(last, 12))


def only(lives: Lives, people: Collection[int]) -> Lives:
    """The part of a book that is about these people."""
    tables = {}
    for name in TABLES:
        table = getattr(lives, name)
        kept = table["person_id"].isin(sorted(people))
        tables[name] = table[kept].reset_index(drop=True)
    return Lives(**tables, known_through=lives.known_through)


def ten_families(last: int = 2034) -> Lives:
    """The hand-written families whose claims come at whole ages.

    The loop plans claims in years. A number without its last digit is the
    family that ``families.py`` wrote the person into.
    """
    lives = families.invented_lives(last)
    people = lives.people
    odd = (people["claim_age_months"] % 12).fillna(0) != 0
    wrote = people["person_id"] // 10
    return only(lives, set(people["person_id"][~wrote.isin(wrote[odd])]))


class Drawn(NamedTuple):
    """A person of the table, with a single year of age and a birth month."""

    number: int
    home: int
    sex: str
    weight: float
    born: int
    code: int
    partner: int | None
    pay: float
    retired: bool
    disabled: bool
    #: Has a survivor's or a dependent's benefit, which nothing here uses.
    survivor: bool
    dependent: bool

    @property
    def birth_year(self) -> int:
        return self.born // 12

    @property
    def age(self) -> int:
        return START - self.birth_year


def person_table(tables: Mapping[str, np.ndarray]) -> pd.DataFrame:
    """The table as the model's reader builds it, without a file."""
    homes = _build_households(
        tables["household"], columns.REQUIRED_HOUSEHOLD_FIELDS
    )
    fields = columns.REQUIRED_PERSON_FIELDS
    return _build_persons(tables["person"], fields, homes, True)[0]


def drawn_people(tables: Mapping[str, np.ndarray], seed: int) -> list[Drawn]:
    """Everybody in the table, by number."""
    found = []
    table = person_table(tables).sort_values("person_id")
    for row in table.itertuples(index=False):
        number, age = int(row.person_id), int(row.age)
        sex = "female" if row.is_female else "male"
        if age in TOP_AGES:
            age = single_year_age(
                number,
                age,
                sex,
                age_shares=lambda code, _: dict.fromkeys(TOP_AGES[code], 1),
                seed=seed,
            )
        found.append(
            Drawn(
                number=number,
                home=int(row.household_id),
                sex=sex,
                weight=float(row.person_weight),
                born=event_month(seed, "birth", START - age, number),
                code=int(row.cps_marital_code),
                partner=known(row.spouse_person_id),
                pay=max(
                    0.0,
                    float(row.employment_income + row.self_employment_income),
                ),
                retired=row.social_security_retirement > 0,
                disabled=row.social_security_disability > 0,
                survivor=row.social_security_survivors > 0,
                dependent=row.social_security_dependents > 0,
            )
        )
    return found


def parents_at_home(drawn: list[Drawn]) -> dict[int, tuple[int, ...]]:
    """The parents of each person under 18, the woman of a couple first.

    They are the home's couple or, without one, its oldest adult. If one of
    them isn't 16 to 50 years older than the child, both are unknown.
    """
    homes: dict[int, list[Drawn]] = {}
    for person in drawn:
        homes.setdefault(person.home, []).append(person)
    found = {}
    for members in homes.values():
        adults = [p for p in members if p.age >= 18]
        couple = [p for p in adults if p.partner is not None]
        need(len(couple) in (0, 2), "a home with more than one couple")
        couple.sort(key=lambda p: (p.sex != "female", p.number))
        oldest = sorted(adults, key=lambda p: (-p.age, p.number))[:1]
        for child in members:
            if child.age < 18:
                older = [p.age - child.age for p in couple or oldest]
                fit = older and all(16 <= years <= 50 for years in older)
                pair = [p.number for p in couple or oldest]
                found[child.number] = tuple(pair) if fit else ()
    return found


def claim_age(person: Drawn, seed: int) -> int | None:
    """The age of the claim, past or planned; nobody under 62 has one."""
    if person.age < 62:
        return None
    if person.retired:
        return draw_claim_age(
            person.number,
            person.age,
            person.birth_year,
            person.sex,
            award_shares=lambda *_: CLAIM_AGES,
            seed=seed,
        )
    if person.age >= 70:
        return 70
    return one_of(person.age + 1, 70, seed, "later claim", person.number)


def career(seed, person, birth_year, stop, last) -> list[tuple]:
    """Made-up pay from the year of 22 on, and none from ``stop`` on."""
    return [
        (person, year, made_up_pay(seed, person, year) if year < stop else 0.0)
        for year in range(birth_year + 22, last + 1)
    ]


@dataclass(frozen=True)
class Opening:
    """The book and the loop's first slice, both for December of ``START``.

    ``left_out`` names what the table says and the book can't hold, or the
    past that a person should have and hasn't, with the people's numbers.
    """

    book: Lives
    first: pd.DataFrame
    left_out: dict[str, list[int]]


class _Past:
    """Collects the rows of the opening book."""

    def __init__(self, seed: int):
        self.seed = seed
        self.rows: dict[str, list] = {name: [] for name in TABLES}

    def marry(self, one, other, year, end=None, ended="") -> None:
        start = event_month(self.seed, "marriage", year, one, other)
        self.rows["marriages"] += [
            (one, other, start, end, ended),
            (other, one, start, end, ended),
        ]

    def wedding_year(self, one: Drawn, other: Drawn) -> int:
        """From the year in which the younger turns 19 to 2022."""
        low = max(one.birth_year, other.birth_year) + 19
        last, numbers = START - 2, (one.number, other.number)
        return one_of(
            min(low, last), last, self.seed, "wedding year", *numbers
        )

    def couples(self, drawn: list[Drawn]) -> None:
        by_number = {p.number: p for p in drawn}
        for one in drawn:
            if one.partner is not None and one.number < one.partner:
                other = by_number[one.partner]
                year = self.wedding_year(one, other)
                self.marry(one.number, other.number, year)

    def former_couples(self, divorced: list[Drawn]) -> list[int]:
        """Pairs off the divorced by age; returns who is left without one."""
        line = sorted(
            (p for p in divorced if p.age >= 30),
            key=lambda p: (p.born, p.number),
        )
        for one, other in zip(line[::2], line[1::2], strict=False):
            pair = one.number, other.number
            year = self.wedding_year(one, other)
            end = one_of(year + 1, START - 1, self.seed, "divorce year", *pair)
            when = event_month(self.seed, "divorce", end, *pair)
            self.marry(*pair, year, when, "divorce")
        paired = {p.number for p in line[: len(line) // 2 * 2]}
        return [p.number for p in divorced if p.number not in paired]

    def late_spouses(self, widowed: list[Drawn], parents, born) -> list[int]:
        """Makes up a dead spouse; returns who is too young to get one."""
        seed = self.seed
        old = [p for p in widowed if p.age >= 30]
        for late, person in enumerate(old, FIRST_LATE):
            alone, year = person.number, person.birth_year
            low, high = max(1929, year - 4), year + 4
            birth_year = one_of(low, high, seed, "late birth year", alone)
            adult = max(birth_year, year) + 19
            low, high = max(2014, adult + 2), START - 1
            end = one_of(low, high, seed, "late death year", alone)
            wedding = one_of(adult, end - 2, seed, "wedding year", alone, late)
            plan = one_of(62, 70, seed, "late claim", late)
            when = event_month(seed, "death", end, late)
            self.marry(alone, late, wedding, when, "death")
            self.rows["people"].append(
                (
                    late,
                    event_month(seed, "birth", birth_year, late),
                    "male" if person.sex == "female" else "female",
                    0.0,
                    None,
                    None,
                    when,
                    None,
                    12 * plan,
                )
            )
            self.rows["careers"] += career(
                seed, late, birth_year, birth_year + plan, end - 1
            )
            for child, pair in parents.items():
                older = born[child] // 12 - birth_year >= 16
                if pair == (alone,) and born[child] < when and older:
                    parents[child] = (alone, late)
        return [p.number for p in widowed if p.age < 30]

    def person(self, person: Drawn, parents: tuple[int, ...]) -> None:
        """Somebody of the table, who is alive at the start."""
        number, year, seed = person.number, person.birth_year, self.seed
        award, plan, stop = None, claim_age(person, seed), START + 1
        if person.disabled and person.age >= 26:
            stop = one_of(year + 26, START, seed, "award year", number)
            award = event_month(seed, "award", stop, number)
        elif plan is not None:
            stop = year + plan
        self.rows["people"].append(
            (
                number,
                person.born,
                person.sex,
                person.weight,
                *(*parents, None, None)[:2],
                None,
                award,
                None if plan is None else 12 * plan,
            )
        )
        years = career(seed, number, year, stop, START)
        if years:
            years[-1] = (number, START, person.pay)
        self.rows["careers"] += years

    def hand_written(self, script: Lives) -> None:
        """The script as of the start: what comes later is left blank."""
        last = month(START, 12)

        def by_then(when: object) -> int | None:
            return None if pd.isna(when) or when > last else int(when)

        for row in script.people.itertuples(index=False):
            if row.birth_month <= last:
                row = row._replace(
                    death_month=by_then(row.death_month),
                    award_month=by_then(row.award_month),
                )
                self.rows["people"].append(tuple(row))
        for row in script.marriages.itertuples(index=False):
            if row.start_month <= last:
                end = by_then(row.end_month)
                ended = "" if end is None else row.ended
                row = row._replace(end_month=end, ended=ended)
                self.rows["marriages"].append(tuple(row))
        careers = script.careers[script.careers["year"] <= START]
        self.rows["careers"] += careers.itertuples(index=False, name=None)


def first_slice(book: Lives, status: dict, homes: dict) -> pd.DataFrame:
    """The loop's roster of everybody who is alive in the book.

    ``status`` holds the marital status of the table's people. Without the
    column ``claimed`` the loop would date every past claim 2025. A column
    ``birth_month`` would stop it at the first newborn, who has none.
    """
    alive = book.people[book.people["death_month"].isna()]
    alive = alive.sort_values("person_id").reset_index(drop=True)
    number, sex = alive["person_id"], alive["sex"]
    partner, state = {}, dict(status)
    after = {"": "married", "divorce": "divorced", "death": "widowed"}
    marriages = book.marriages.sort_values(KEYS["marriages"])
    for row in marriages.itertuples(index=False):
        state[row.person_id] = after[row.ended]
        if row.ended == "":
            partner[row.person_id] = row.spouse_person_id
    children = alive["parent_person_id"].value_counts()
    pay = book.careers[book.careers["year"] == START]
    pay = pay.set_index("person_id")["earnings"]
    born, award = alive["birth_month"] // 12, alive["award_month"] // 12
    plan = alive["claim_age_months"] // 12
    claimed = (born + plan <= START).fillna(False).astype(bool)
    return pd.DataFrame(
        {
            "person_id": number,
            "year": START,
            "sex": sex.astype(object),
            "weight": alive["weight"],
            "birth_year": born,
            "age": START - born,
            "spouse_person_id": number.map(partner).astype("Int64"),
            "marital_status": [state.get(i, "never_married") for i in number],
            "parent_person_id": alive["parent_person_id"],
            "second_parent_person_id": alive["second_parent_person_id"],
            "parity": number.map(children)
            .fillna(0)
            .astype("Int64")
            .where(sex == "female"),
            "di_entitled": award.notna().astype(bool),
            "di_award_year": award,
            "claim_age": plan,
            "claimed": claimed,
            "claim_year": (born + plan).where(claimed),
            "earnings": number.map(pay).fillna(0.0).astype(float),
            "household_id": number.map(homes).astype("int64"),
        }
    )


def opening(
    tables: Mapping[str, np.ndarray], seed: int, script: Lives
) -> Opening:
    """The book and the first slice from the table and the ten families."""
    drawn = drawn_people(tables, seed)
    taken = set(script.people["person_id"])
    need(
        max(taken) < FIRST_LATE
        and all(p.number >= FIRST_LATE + len(drawn) for p in drawn),
        "a number of the table that somebody else can have",
    )
    parents = parents_at_home(drawn)
    born = {p.number: p.born for p in drawn}
    single = [p for p in drawn if p.partner is None and p.age >= 18]
    codes = {WIDOWED: "widowed", NEVER_MARRIED: "never_married"}
    status = {p.number: codes.get(p.code, "divorced") for p in single}
    groups = {state: [] for state in ("widowed", "never_married", "divorced")}
    for person in single:
        groups[status[person.number]].append(person)

    past = _Past(seed)
    past.couples(drawn)
    no_former = past.former_couples(groups["divorced"])
    no_late = past.late_spouses(groups["widowed"], parents, born)
    for person in drawn:
        past.person(person, parents.get(person.number, ()))
    past.hand_written(script)
    book = make_book(past.rows, START)

    homes = {p.number: p.home for p in drawn}
    first_home = script.homes.sort_values("year").groupby("person_id")
    first_home = first_home["household_id"].first().to_dict()
    # Who dies in the first year has no home in the script, and lives alone.
    homes |= {i: first_home.get(i, i) for i in taken}
    left_out = {
        "disability dollars before 26, so no award": [
            p.number for p in drawn if p.disabled and p.age < 26
        ],
        "pay before 22, which the book has no place for": [
            p.number for p in drawn if p.pay > 0 and p.age < 22
        ],
        "divorced, without a former spouse": no_former,
        "widowed, without a late spouse": no_late,
        "under 18, parents unknown": [i for i, p in parents.items() if not p],
        "survivors' dollars, which nothing here uses": [
            p.number for p in drawn if p.survivor
        ],
        "dependents' dollars, which nothing here uses": [
            p.number for p in drawn if p.dependent
        ],
        "separated, or with a partner elsewhere, and divorced here": [
            p.number for p in groups["divorced"] if p.code != DIVORCED
        ],
    }
    return Opening(
        book=book,
        first=first_slice(book, status, homes),
        left_out={what: sorted(who) for what, who in left_out.items()},
    )


def drawn_opening(
    seed: int, script: Lives, households: int = HOUSEHOLDS
) -> tuple[dict[str, np.ndarray], Opening]:
    """The table for a seed, and the opening that it gives."""
    tables = draw_invented_frame(n_households=households, seed=seed)
    return tables, opening(tables, seed, script)


def same_people(
    tables: Mapping[str, np.ndarray], start: Opening, script: Lives
) -> int:
    """The table, the book and the first slice have the same drawn people.

    This reads the raw table, not what ``opening`` made of it. It compares
    sexes, weights and partners in all three, and homes in the table and the
    slice, because the book has homes from 2025 on. It returns how many
    people it compared.
    """
    weights = {int(r["household_id"]): r for r in tables["household"]}
    lines = {
        (int(r["person_household_id"]), int(r["A_LINENO"])): int(
            r["person_id"]
        )
        for r in tables["person"]
    }
    table = {}
    for row in tables["person"]:
        home = int(row["person_household_id"])
        sex = {1: "male", 2: "female"}[int(row["A_SEX"])]
        weight = float(weights[home]["household_weight"])
        partner = lines.get((home, int(row["A_SPOUSE"])))
        table[int(row["person_id"])] = sex, weight, partner, home

    hand = set(script.people["person_id"])
    married = start.book.marriages[start.book.marriages["end_month"].isna()]
    partner = married.set_index("person_id")["spouse_person_id"].to_dict()
    in_book = {
        row.person_id: (row.sex, row.weight, partner.get(row.person_id))
        for row in start.book.people.itertuples()
        if pd.isna(row.death_month) and row.person_id not in hand
    }
    in_slice = {
        row.person_id: (
            row.sex,
            row.weight,
            known(row.spouse_person_id),
            row.household_id,
        )
        for row in start.first.itertuples()
        if row.person_id not in hand
    }
    without_home = {person: cells[:3] for person, cells in table.items()}
    for name, want, found in (
        ("book", without_home, in_book),
        ("first slice", table, in_slice),
    ):
        lost = sorted(want.keys() - found.keys())
        more = sorted(found.keys() - want.keys())
        assert not lost, f"the {name} lacks {lost} of the table"
        assert not more, f"the {name} has {more}, who aren't in the table"
        odd = [i for i in sorted(want) if want[i] != found[i]]
        assert not odd, f"the {name} has other facts than the table for {odd}"
    return len(table)
