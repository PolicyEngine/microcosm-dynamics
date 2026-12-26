"""From the loop's yearly rosters to the book of lives.

INVENTED DATA. The loop knows in which year something happens; the book needs
the month. A drawn event gets its month from a hash, a hand-written one from
the script. Nothing here takes a law, so no law's date can get into the book.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

import pandas as pd
from joined_run_invented.book import KEYS, TABLES, Lives, month, need
from joined_run_invented.dates import known
from joined_run_invented.opening import (
    START,
    event_month,
    make_book,
    only,
)
from joined_run_invented.steps import Script, couples


class _Months:
    """The month of each event that the loop has dated by year."""

    def __init__(self, seed: int, script: Script):
        self.seed, self.script = seed, script

    def birth(self, name: int | None, mother: int, year: int) -> int:
        """A newborn's month: the mother and the year tell it from others."""
        if name is not None:
            return int(self.script.people[name].birth_month)
        return event_month(self.seed, "newborn", year, mother)

    def of_person(
        self, name: int | None, kind: str, year: int, person: int
    ) -> int:
        if name is None:
            return event_month(self.seed, kind, year, person)
        when = known(getattr(self.script.people[name], f"{kind}_month"))
        right = when is not None and when // 12 == year
        need(right, f"the script has no {kind} of {name} in {year}")
        return when

    def of_couple(self, kind: str, year: int, pair: tuple[int, int]) -> int:
        if not set(pair) & set(self.script.people):
            return event_month(self.seed, kind, year, *pair)
        cell = {"marriage": "start_month", "divorce": "end_month"}[kind]
        for row in self.script.marriages:
            when = known(getattr(row, cell))
            same = (row.person_id, row.spouse_person_id) == pair
            if same and when is not None and when // 12 == year:
                return when
        raise ValueError(f"the script has no {kind} of {pair} in {year}")


def deaths_by_person(
    rosters: Mapping[int, dict], death_log: Mapping[int, pd.DataFrame]
) -> dict[int, int]:
    """The year of each death; nobody leaves the rosters in another way."""
    found: dict[int, int] = {}
    for year in sorted(rosters)[1:]:
        dead = {int(person) for person in death_log[year]["person_id"]}
        gone = rosters[year - 1].keys() - rosters[year].keys()
        odd = sorted(dead ^ gone)
        need(not odd, f"{year}: {odd} left without a death, or died and stay")
        found |= dict.fromkeys(sorted(dead), year)
    return found


def _marriages(opening: Lives, slices, died, death_month, months) -> list:
    """Both sides of every marriage.

    A couple of one December that is none a year later has parted: by death
    if one of the two died in that year, in the month of the first death.
    """
    found = [list(row) for row in opening.marriages.itertuples(index=False)]
    open_ = {}
    for row in found:
        if pd.isna(row[3]):
            open_.setdefault(tuple(sorted(row[:2])), []).append(row)
    now = couples(slices[START])
    need(now == set(open_), "the book and the roster have other couples")
    for year in sorted(slices)[1:]:
        before, now = now, couples(slices[year])
        for pair in sorted(before - now):
            dead = [person for person in pair if died.get(person) == year]
            if dead:
                end = min(death_month[person] for person in dead), "death"
            else:
                end = months.of_couple("divorce", year, pair), "divorce"
            for row in open_.pop(pair):
                row[3:] = end
        for pair in sorted(now - before):
            start = months.of_couple("marriage", year, pair)
            open_[pair] = [[*pair, start, None, ""]]
            open_[pair] += [[*pair[::-1], start, None, ""]]
            found += open_[pair]
    return [tuple(row) for row in found]


def history(
    opening: Lives,
    slices: Iterable[pd.DataFrame],
    death_log: Mapping[int, pd.DataFrame],
    seed: int,
    script: Lives,
) -> Lives:
    """The book from the opening book and every December's roster.

    Whoever died before the loop stays as the opening book has them. Sex,
    weight and parents come from the first roster with the person, the award
    and the claim plan from the last one. A claim plan in the year of a death
    can come before the death: that person has claimed in the book, but not
    in the loop, where the dead do nothing else in their last year.
    """
    slices = {int(frame["year"].iloc[0]): frame for frame in slices}
    years = sorted(slices)
    need(years == list(range(START, years[-1] + 1)), "a year is missing")
    need(opening.known_through == month(START, 12), "another opening")
    hand = Script(script)
    months = _Months(seed, hand)
    rosters = {
        year: {
            int(row.person_id): row
            for row in slices[year].itertuples(index=False)
        }
        for year in years
    }
    first, last = {}, {}
    for year in years:
        first = rosters[year] | first
        last |= rosters[year]
    names = {
        person: hand.name(person, row.parent_person_id, row.birth_year)
        for person, row in first.items()
    }
    died = deaths_by_person(rosters, death_log)
    death_month = {
        person: months.of_person(names[person], "death", year, person)
        for person, year in died.items()
    }

    people = []
    before = opening.people.set_index("person_id", drop=False)
    for row in before.itertuples(index=False):
        if row.person_id not in first:
            gone = not pd.isna(row.death_month)
            need(gone, f"{row.person_id} is alive, but not in the loop")
            people.append(tuple(row))
    for person in sorted(first):
        row, end, name = first[person], last[person], names[person]
        parents = known(row.parent_person_id), known(
            row.second_parent_person_id
        )
        award, year = None, known(end.di_award_year)
        if person in before.index:
            born = int(before.at[person, "birth_month"])
            award = known(before.at[person, "award_month"])
        else:
            born = months.birth(name, parents[0], int(row.birth_year))
        if award is None and year is not None:
            award = months.of_person(name, "award", year, person)
        plan = known(end.claim_age)
        people.append(
            (
                person,
                born,
                row.sex,
                float(row.weight),
                *parents,
                death_month.get(person),
                award,
                None if plan is None else 12 * plan,
            )
        )

    careers = list(opening.careers.itertuples(index=False, name=None))
    homes = list(opening.homes.itertuples(index=False, name=None))
    for year in years[1:]:
        for person, row in rosters[year].items():
            if year >= row.birth_year + 22:
                careers.append((person, year, float(row.earnings)))
            homes.append((person, year, int(row.household_id)))
    return make_book(
        {
            "people": people,
            "marriages": _marriages(
                opening, slices, died, death_month, months
            ),
            "careers": careers,
            "homes": homes,
        },
        years[-1],
    )


CELLS = (
    "year of birth",
    "sex",
    "weight",
    "first parent",
    "second parent",
    "partner",
    "year of award",
    "claimed",
    "pay",
    "home",
)


def in_book(lives: Lives, year: int) -> dict[int, tuple]:
    """Who lives at the end of a year, and how, from the book alone.

    A claim counts only for somebody without an award, as in ``dates``. Pay
    and a home without a living person show up as a person of their own.
    """
    end = month(year, 12)
    partner = {
        row.person_id: row.spouse_person_id
        for row in lives.marriages.itertuples()
        if row.start_month <= end
        and (pd.isna(row.end_month) or row.end_month > end)
    }
    pay, home = (
        table[table["year"] == year].set_index("person_id")[cell].to_dict()
        for table, cell in (
            (lives.careers, "earnings"),
            (lives.homes, "household_id"),
        )
    )
    found = {
        person: ("nobody", pay.get(person), home.get(person))
        for person in pay.keys() | home.keys()
    }
    for row in lives.people.itertuples():
        death, award = known(row.death_month), known(row.award_month)
        if row.birth_month > end or (death is not None and death <= end):
            continue
        award = award // 12 if award is not None and award <= end else None
        plan = known(row.claim_age_months)
        claimed = plan is not None and row.birth_month + plan <= end
        person = row.person_id
        found[person] = (
            row.birth_month // 12,
            row.sex,
            row.weight,
            known(row.parent_person_id),
            known(row.second_parent_person_id),
            partner.get(person),
            award,
            claimed and award is None,
            pay.get(person),
            home.get(person),
        )
    return found


def in_roster(frame: pd.DataFrame, year: int) -> dict[int, tuple]:
    """The same from the loop's roster.

    The book has no pay before the year of turning 22, and homes from the
    first year after the start.
    """
    found = {}
    for row in frame.itertuples():
        award = known(row.di_award_year)
        found[int(row.person_id)] = (
            row.birth_year,
            row.sex,
            row.weight,
            known(row.parent_person_id),
            known(row.second_parent_person_id),
            known(row.spouse_person_id),
            award,
            bool(row.claimed) and award is None,
            row.earnings if year - row.birth_year >= 22 else None,
            row.household_id if year > START else None,
        )
    return found


def gives_back(lives: Lives, slices: Iterable[pd.DataFrame]) -> int:
    """The book alone gives back every December's roster.

    It sees no months. Returns how many people-years it compared.
    """
    compared = 0
    for frame in slices:
        year = int(frame["year"].iloc[0])
        book, roster = in_book(lives, year), in_roster(frame, year)
        lost = sorted(roster.keys() - book.keys())
        more = sorted(book.keys() - roster.keys())
        assert not lost, f"{year}: the book lacks {lost}"
        assert not more, f"{year}: the book has {more}, who aren't there"
        for person, cells in roster.items():
            rows = zip(CELLS, cells, book[person], strict=True)
            odd = [what for what, one, other in rows if one != other]
            assert not odd, f"{year}: {person} has another {', '.join(odd)}"
        compared += len(roster)
    return compared


def hand_written_part(lives: Lives, script: Lives) -> tuple[Lives, dict]:
    """The script's families in a book, and the names of their newborns.

    The book keeps the loop's numbers. The names turn a newborn's number into
    the script's.
    """
    hand, names = Script(script), {}
    for row in lives.people.itertuples():
        name = hand.name(
            row.person_id, row.parent_person_id, row.birth_month // 12
        )
        if name is not None:
            names[row.person_id] = name
    loop_born = {one: name for one, name in names.items() if one != name}
    return only(lives, set(names)), loop_born


def rows_by_key(table: pd.DataFrame, keys: list[str]) -> dict[tuple, tuple]:
    """Each row by its key, with None for a missing cell."""
    order = [*keys, *(cell for cell in table if cell not in keys)]
    return {
        row[: len(keys)]: tuple(None if pd.isna(c) else c for c in row)
        for row in table[order].itertuples(index=False, name=None)
    }


def same_families(lives: Lives, script: Lives) -> None:
    """The hand-written families come back as the script has them.

    A newborn is known by mother and year; its sex is drawn, so it doesn't
    count.
    """
    part, names = hand_written_part(lives, script)
    assert part.known_through == script.known_through, "another last month"
    sexes = script.people.set_index("person_id")["sex"]
    for name, keys in KEYS.items():
        table = getattr(part, name).copy()
        people = [cell for cell in TABLES[name] if cell.endswith("person_id")]
        table[people] = table[people].replace(names)
        if name == "people":
            newborn = table["person_id"].isin(names.values())
            table.loc[newborn, "sex"] = table["person_id"].map(sexes)
        found = rows_by_key(table, keys)
        want = rows_by_key(getattr(script, name), keys)
        every = sorted(want.keys() | found.keys())
        odd = [key for key in every if want.get(key) != found.get(key)]
        shown = [(want.get(key), found.get(key)) for key in odd[:3]]
        assert not odd, f"{name}: the script and the loop differ: {shown}"
