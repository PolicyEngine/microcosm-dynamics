"""The book of lives: what happened to each person, whatever the law.

A month is the integer ``12 * year + month - 1``. Every birthday falls on the
2nd, so a person is n months old from the month ``birth_month + n`` on.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

import numpy as np
import pandas as pd

HEADING = """INVENTED DATA - NOT A RESULT
Stand-ins:
- stand_in_insured, for the insured-status test: four credits for each year
  with pay before first eligibility. Its inputs are simpler than the real
  test's: yearly pay only, and nothing about recent work."""

#: Column types; a capital I allows a missing value. What missing means:
#: unknown parent, still alive, never disabled, no plan, still married.
TABLES = {
    "people": {
        "person_id": "int64",
        "birth_month": "int64",
        "sex": "str",
        "weight": "float64",
        "parent_person_id": "Int64",
        "second_parent_person_id": "Int64",
        "death_month": "Int64",
        "award_month": "Int64",
        "claim_age_months": "Int64",
    },
    "marriages": {
        "person_id": "int64",
        "spouse_person_id": "int64",
        "start_month": "int64",
        "end_month": "Int64",
        "ended": "str",
    },
    "careers": {"person_id": "int64", "year": "int64", "earnings": "float64"},
    "homes": {"person_id": "int64", "year": "int64", "household_id": "int64"},
}
KEYS = {
    "people": ["person_id"],
    "marriages": ["person_id", "start_month"],
    "careers": ["person_id", "year"],
    "homes": ["person_id", "year"],
}


def month(year: int, number: int) -> int:
    """The month ``number`` (1 to 12) of ``year`` as an integer."""
    return 12 * year + number - 1


def month_text(value: int) -> str:
    return f"{value // 12}-{value % 12 + 1:02d}"


def need(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True)
class Lives:
    """The four tables and the last month that they cover.

    Nobody without a death month dies by ``known_through``.
    """

    people: pd.DataFrame
    marriages: pd.DataFrame
    careers: pd.DataFrame
    homes: pd.DataFrame
    known_through: int

    def __post_init__(self):
        for name in TABLES:
            object.__setattr__(self, name, getattr(self, name).copy())
        self.check_columns()
        for name, keys in KEYS.items():
            table = getattr(self, name)
            need(not table[keys].duplicated().any(), f"{name}: a repeated key")
            known = table["person_id"].isin(self.people["person_id"])
            need(known.all(), f"{name}: a person who isn't in people")
        self._check_people()
        self._check_marriages()
        self._check_careers()

    def check_columns(self) -> None:
        """No other column, so no law's date can get into the book."""
        for name, types in TABLES.items():
            columns = getattr(self, name).dtypes.items()
            found = {column: str(kind) for column, kind in columns}
            need(found == types, f"{name}: columns {found}, not {types}")

    def _check_people(self) -> None:
        p = self.people
        born, last = p["birth_month"], self.known_through
        for column in ("parent_person_id", "second_parent_person_id"):
            known = p[column].dropna().isin(p["person_id"])
            need(known.all(), "an unknown parent")
        need(p["sex"].isin(["female", "male"]).all(), "sex")
        need((np.isfinite(p["weight"]) & (p["weight"] >= 0)).all(), "weight")
        need((born <= last).all(), "a birth after known_through")
        need(p["death_month"].dropna().between(1, last).all(), "late death")
        need((p["death_month"] > born).fillna(True).all(), "early death")
        # Awards from 62 on would meet a claim: not covered.
        age = (p["award_month"] - born).dropna()
        need(age.between(216, 743).all(), "an award outside ages 18 to 61")
        need(p["award_month"].dropna().le(last).all(), "a late award")
        alive = (p["award_month"] < p["death_month"]).fillna(True)
        need(alive.all(), "an award after the death")
        plan = p["claim_age_months"].dropna()
        need(plan.between(744, 840).all(), "a claim plan outside 62 to 70")

    def _check_marriages(self) -> None:
        m = self.marriages
        both = ["person_id", "spouse_person_id"]
        rows = {tuple(r) for r in m.fillna({"end_month": -1}).to_numpy()}
        mirror = m.rename(columns=dict(zip(both, both[::-1], strict=True)))
        mirror = mirror[m.columns].fillna({"end_month": -1})
        need(
            rows == {tuple(r) for r in mirror.to_numpy()},
            "the two partners of a marriage disagree",
        )
        open_ = m["end_month"].isna()
        need((open_ == m["ended"].eq("")).all(), "an end without a reason")
        need(m["ended"].isin(["", "divorce", "death"]).all(), "ended")
        died = self.people.set_index("person_id")["death_month"]
        first = pd.concat([m[c].map(died) for c in both], axis=1).min(axis=1)
        end = m["end_month"]
        need(
            (end.isna() | (end > m["start_month"])).all()
            and (first.isna() | (end <= first)).fillna(False).all()
            and (end == first)[m["ended"].eq("death")].fillna(False).all(),
            "a marriage that ends at the wrong time",
        )
        m = m.sort_values(KEYS["marriages"])
        later = m.groupby("person_id")["start_month"].shift(-1)
        over = (m["end_month"] <= later).fillna(False)
        need((later.isna() | over).all(), "two marriages at once")
        # Whether a child's benefit can start after a marriage has ended
        # depends on whether it had started before, 402(d)(1)(B) and (D).
        parents = ["parent_person_id", "second_parent_person_id"]
        known = self.people[parents].notna().any(axis=1)
        born = self.people[known].set_index("person_id")["birth_month"]
        over = m["end_month"] < m["person_id"].map(born) + 216
        need(
            not over.fillna(False).any(),
            "a marriage that ended before 18, of somebody with a parent here",
        )

    def _check_careers(self) -> None:
        """Every year from the one in which the person turns 22.

        The year of a death may be left out, for no pay in it.
        """
        c = self.careers
        need((np.isfinite(c["earnings"]) & (c["earnings"] >= 0)).all(), "pay")
        people = self.people.set_index("person_id")
        for person, years in c.groupby("person_id")["year"]:
            start = max(people.at[person, "birth_month"] // 12 + 22, 1951)
            death = people.at[person, "death_month"]
            whole = set(years) == set(range(start, years.max() + 1))
            need(whole, f"careers: person {person} lacks a year")
            alive = pd.isna(death) or years.max() <= death // 12
            need(alive, f"careers: person {person} has pay after death")

    def digest(self) -> str:
        """A hash of every value and of ``known_through``.

        The order of the rows doesn't count.
        """
        self.check_columns()
        found = hashlib.sha256(f"{self.known_through}\n".encode())
        for name, keys in KEYS.items():
            table = getattr(self, name).sort_values(keys)
            found.update(table.to_csv(index=False).encode())
        return found.hexdigest()


def family_numbers(lives: Lives) -> dict[int, int]:
    """Each person's family: the lowest number in it.

    A family is everybody who is linked by marriage or parenthood, through
    others too. A link lasts after a divorce or a death.
    """
    links = {person: set() for person in lives.people["person_id"]}
    pairs = [lives.marriages[["person_id", "spouse_person_id"]]]
    for column in ("parent_person_id", "second_parent_person_id"):
        pairs.append(lives.people[["person_id", column]].dropna())
    for table in pairs:
        for one, other in table.itertuples(index=False, name=None):
            links[one].add(other)
            links[other].add(one)
    families = {}
    for lowest in sorted(links):
        new = {lowest} - families.keys()
        while new:
            families |= dict.fromkeys(new, lowest)
            new = set().union(*(links[p] for p in new)) - families.keys()
    return families
