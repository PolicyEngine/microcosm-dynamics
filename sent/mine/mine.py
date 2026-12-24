"""A second way from the loop's rosters to a book of lives.

It reads the opening book, each December's roster, the deaths by year, the
seed and the script, and nothing else. Plain dictionaries, no table joins.
"""

import hashlib
import math

import pandas as pd

LAST_OPEN = 2024
# The design leaves the word open; the program says "newborn".
NEWBORN = "newborn"


def blank(value):
    return value is None or value is pd.NA or value != value


def number(value):
    return None if blank(value) else int(value)


def drawn_month(seed, kind, year, *people):
    text = f"joined_run|{seed}|{kind}|{year}"
    for person in sorted(people):
        text += f"|{person}"
    first_eight = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    return year * 12 + int(first_eight, 16) % 12


def rows_of(table):
    return table.to_dict("records")


def my_history(opening_book, slices, death_log, seed, script):
    """The four tables as dictionaries, keyed by person (and year or start)."""
    years = [int(s["year"].iloc[0]) for s in slices]
    assert years == list(range(LAST_OPEN, LAST_OPEN + len(slices)))
    roster = {
        y: {int(r["person_id"]): r for r in rows_of(s)}
        for y, s in zip(years, slices)
    }
    died_in = {}
    for y, table in death_log.items():
        for p in table["person_id"]:
            assert int(p) not in died_in, f"{p} dies twice"
            died_in[int(p)] = int(y)

    s_people = {int(r["person_id"]): r for r in rows_of(script.people)}
    by_mother = {}
    for p, r in s_people.items():
        mother = number(r["parent_person_id"])
        if mother is not None and r["birth_month"] // 12 > LAST_OPEN:
            by_mother[mother, int(r["birth_month"] // 12)] = p
    s_wed = {}
    for r in rows_of(script.marriages):
        pair = frozenset((int(r["person_id"]), int(r["spouse_person_id"])))
        s_wed.setdefault(pair, set()).add(
            (int(r["start_month"]), number(r["end_month"]), r["ended"])
        )

    opened = {int(r["person_id"]): r for r in rows_of(opening_book.people)}
    seen = {}  # person: list of (year, row)
    for y in years:
        for p, r in roster[y].items():
            seen.setdefault(p, []).append((y, r))

    alias = {}  # loop's number: script's number
    for p, stay in seen.items():
        if p in s_people:
            alias[p] = p
            continue
        first = stay[0][1]
        mother = number(first.get("parent_person_id"))
        key = (mother, int(first["birth_year"]))
        if key in by_mother:
            alias[p] = by_mother[key]

    people = {}
    for p, r in opened.items():
        if p not in seen:
            assert number(r["death_month"]) is not None, f"{p} vanished"
            people[p] = {
                "born": int(r["birth_month"]),
                "sex": r["sex"],
                "weight": float(r["weight"]),
                "parents": (
                    number(r["parent_person_id"]),
                    number(r["second_parent_person_id"]),
                ),
                "death": number(r["death_month"]),
                "award": number(r["award_month"]),
                "plan": number(r["claim_age_months"]),
            }
    for p, stay in seen.items():
        ys = [y for y, _ in stay]
        assert ys == list(range(ys[0], ys[-1] + 1)), f"{p} comes and goes"
        first, last = stay[0][1], stay[-1][1]
        if ys[-1] < years[-1]:
            assert died_in.get(p) == ys[-1] + 1, f"{p} is lost in {ys[-1] + 1}"
        else:
            assert p not in died_in, f"{p} is dead and there"
        hand = s_people.get(alias.get(p))
        if p in opened:
            born = int(opened[p]["birth_month"])
        elif hand is not None:
            born = int(hand["birth_month"])
        else:
            born = drawn_month(
                seed,
                NEWBORN,
                int(first["birth_year"]),
                int(first["parent_person_id"]),
            )
        death = None
        if p in died_in:
            if hand is not None:
                death = int(hand["death_month"])
                assert death // 12 == died_in[p]
            else:
                death = drawn_month(seed, "death", died_in[p], p)
        award_year = number(last["di_award_year"])
        award = number(opened[p]["award_month"]) if p in opened else None
        if award is None and award_year is not None:
            if hand is not None:
                award = int(hand["award_month"])
                assert award // 12 == award_year
            else:
                award = drawn_month(seed, "award", award_year, p)
        plan = number(last["claim_age"])
        people[p] = {
            "born": born,
            "sex": first["sex"],
            "weight": float(first["weight"]),
            "parents": (
                number(first["parent_person_id"]),
                number(first["second_parent_person_id"]),
            ),
            "death": death,
            "award": award,
            "plan": None if plan is None else plan * 12,
        }

    # Marriages: who is linked to whom each December.
    def pairs(y):
        found = {}
        for p, r in roster[y].items():
            q = number(r["spouse_person_id"])
            if q is not None:
                found.setdefault(frozenset((p, q)), set()).add(p)
        for pair, sides in found.items():
            assert sides == pair, f"{y}: one-sided {sorted(pair)}"
        return set(found)

    wed = []  # [pair, start, end, why]
    current = {}
    for r in rows_of(opening_book.marriages):
        one, other = int(r["person_id"]), int(r["spouse_person_id"])
        if one < other:
            row = [
                frozenset((one, other)),
                int(r["start_month"]),
                number(r["end_month"]),
                r["ended"],
            ]
            wed.append(row)
            if row[2] is None:
                current[row[0]] = row
    assert set(current) == pairs(years[0]), "open marriages at the start"
    for y in years[1:]:
        now = pairs(y)
        for pair in sorted(set(current) - now, key=sorted):
            row = current.pop(pair)
            gone = [p for p in pair if died_in.get(p) == y]
            if gone:
                row[2] = min(people[p]["death"] for p in gone)
                row[3] = "death"
            else:
                names = [alias.get(p) for p in pair]
                row[3] = "divorce"
                if all(n is not None for n in names):
                    ends = [
                        e
                        for _, e, why in s_wed[frozenset(names)]
                        if why == "divorce" and e // 12 == y
                    ]
                    assert len(ends) == 1
                    row[2] = ends[0]
                else:
                    row[2] = drawn_month(seed, "divorce", y, *pair)
        for pair in sorted(now - set(current), key=sorted):
            names = [alias.get(p) for p in pair]
            if all(n is not None for n in names):
                starts = [
                    b for b, _, _ in s_wed[frozenset(names)] if b // 12 == y
                ]
                assert len(starts) == 1
                start = starts[0]
            else:
                start = drawn_month(seed, "marriage", y, *pair)
            row = [pair, start, None, ""]
            wed.append(row)
            current[pair] = row
    marriages = {}
    for pair, start, end, why in wed:
        a, b = sorted(pair)
        for one, other in ((a, b), (b, a)):
            assert (one, start) not in marriages, "two weddings in a month"
            marriages[one, start] = (other, end, why)

    careers = {
        (int(r["person_id"]), int(r["year"])): float(r["earnings"])
        for r in rows_of(opening_book.careers)
    }
    homes = {}
    for y in years[1:]:
        for p, r in roster[y].items():
            homes[p, y] = int(r["household_id"])
            if y - int(r["birth_year"]) >= 22:
                pay = float(r["earnings"])
                assert math.isfinite(pay)
                careers[p, y] = pay
    return {
        "people": people,
        "marriages": marriages,
        "careers": careers,
        "homes": homes,
        "until": years[-1] * 12 + 11,
    }


def as_plain(book):
    """A book of the program in the same plain form."""
    out = {
        "people": {},
        "marriages": {},
        "careers": {},
        "homes": {},
        "until": int(book.known_through),
    }
    for r in rows_of(book.people):
        assert int(r["person_id"]) not in out["people"], "doubled"
        out["people"][int(r["person_id"])] = {
            "born": int(r["birth_month"]),
            "sex": r["sex"],
            "weight": float(r["weight"]),
            "parents": (
                number(r["parent_person_id"]),
                number(r["second_parent_person_id"]),
            ),
            "death": number(r["death_month"]),
            "award": number(r["award_month"]),
            "plan": number(r["claim_age_months"]),
        }
    for r in rows_of(book.marriages):
        key = int(r["person_id"]), int(r["start_month"])
        assert key not in out["marriages"], "doubled"
        out["marriages"][key] = (
            int(r["spouse_person_id"]),
            number(r["end_month"]),
            r["ended"],
        )
    for name, cell in (("careers", "earnings"), ("homes", "household_id")):
        for r in rows_of(getattr(book, name)):
            key = int(r["person_id"]), int(r["year"])
            assert key not in out[name], "doubled"
            value = r[cell]
            out[name][key] = float(value) if name == "careers" else int(value)
    return out


def differences(mine, theirs):
    """Every cell that isn't the same in both, in words."""
    found = []
    if mine["until"] != theirs["until"]:
        found.append(f"until: {mine['until']} / {theirs['until']}")
    for name in ("people", "marriages", "careers", "homes"):
        a, b = mine[name], theirs[name]
        found += [f"{name}: only mine {k} {a[k]}" for k in sorted(a.keys() - b.keys())]
        found += [f"{name}: only theirs {k} {b[k]}" for k in sorted(b.keys() - a.keys())]
        found += [
            f"{name}: {k}: mine {a[k]}, theirs {b[k]}"
            for k in sorted(a.keys() & b.keys())
            if a[k] != b[k]
        ]
    return found
