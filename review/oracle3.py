"""A slow calculation of the averages and the eight cases, from the plan.

Plain dictionaries and exact sums. It imports nothing of the project.

pay:       {person: [(year, amount or None, age or None), ...]}
history:   {person: [row, ...]} with every report, also "never married"
           row: dict(birth, marriage, order, start, how, end, separation,
                     spouse)
"""

import math
from fractions import Fraction
from statistics import median

FIRST_SURVEY_YEAR = 1968
SKIPPED = range(1997, 2013, 2)
OPTIONS = ("main", "ALL_AGES", "OWN_ONLY")


def birth_year(person, pay, history, ages=None):
    """One reported year, else the middle of year minus age, else the age."""
    told = {r["birth"] for r in history.get(person, ()) if r["birth"]}
    if len(told) > 1:
        return None
    if told:
        return told.pop()
    seen = [
        year - age
        for year, _, age in pay.get(person, ())
        if age is not None and 14 <= age <= 90
    ]
    if seen:
        return int(round(float(median(seen))))
    age = (ages or {}).get(person)
    if age is not None and 2 <= age <= 125:
        return 2010 - age
    return None


def yearly(rows):
    """The sum of the amounts in each year. A year of blanks isn't one.

    A year with a loss is on the record, with zero pay.
    """
    out = {}
    for year, amount, _ in rows:
        if amount is not None:
            out.setdefault(year, []).append(amount)
    totals = {year: math.fsum(v) for year, v in out.items()}
    return {y: 0.0 if v < 0 else v for y, v in totals.items()}


def survey_record(rows, birth, last):
    """What the cohort's builder keeps: no year without an answer."""
    if birth is None:
        return {}
    known = {
        y: v
        for y, v in yearly(rows).items()
        if FIRST_SURVEY_YEAR <= y <= last
    }
    filled = dict(known)
    for year in SKIPPED:
        if year <= last and year not in known:
            beside = [known[y] for y in (year - 1, year + 1) if y in known]
            if beside:
                filled[year] = sum(beside) / len(beside)
    return {y: v for y, v in filled.items() if y >= birth + 22}


def marriages_at(rows, year):
    """Marriages in force at the end of the year, and if one has no date."""
    held, undated = [], False
    for r in rows:
        if not r["marriage"]:
            continue
        if r["start"] is None:
            undated = True
            continue
        if r["start"] > year:
            continue
        if r["how"] == "intact":
            held.append(r)
        elif r["how"] == "separated":
            # Separated people count as married, but the date must be known.
            if r["separation"] is None:
                undated = True
            else:
                held.append(r)
        elif r["how"] in ("divorce", "widowhood"):
            if r["end"] is None:
                undated = True
            elif r["end"] > year:
                held.append(r)
        else:
            undated = True
    return held, undated


def married_to(rows, year):
    """'married', 'single' or 'unknown', the spouse, and how many at once."""
    held, undated = marriages_at(rows, year)
    if held:
        last = max(held, key=lambda r: (r["start"], r["order"] or -1))
        return "married", last["spouse"], len(held)
    return ("unknown" if undated else "single"), None, 0


def person_result(person, birth, records, history, index):
    """Own and shared average and the cases, under each of three options."""
    own = {
        y: v
        for y, v in records.get(person, {}).items()
        if birth + 22 <= y <= birth + 62
    }
    base = birth + 60
    cases = set()
    if not own:
        cases.add(1)
    if person not in history:
        cases.add(2)
    strict, loose = {}, {}
    for year, mine in own.items():
        status, spouse, number = married_to(history.get(person, ()), year)
        if status == "unknown":
            cases.add(3)
        if number > 1:
            cases.add(4)
        if status != "married":
            strict[year] = loose[year] = mine
            continue
        theirs = records.get(spouse) if spouse is not None else None
        if spouse is not None and spouse in history:
            back, other, _ = married_to(history[spouse], year)
            if back != "married" or other != person:
                cases.add(7)
        if not theirs:
            cases.add(5)
            loose[year] = mine
        elif year not in theirs:
            cases.add(6)
            loose[year] = mine / 2
        else:
            strict[year] = loose[year] = (mine + theirs[year]) / 2
    # Pay is moved to the wages of the year of turning 60, up to that year.
    needed = {base} | {y for y in own if y < base}
    no_index = bool(own) and any(y not in index for y in needed)

    def mean(amounts, count):
        return (
            math.fsum(
                v * index[base] / index[y] if y < base else v
                for y, v in amounts.items()
            )
            / count
        )

    out = {}
    for option in OPTIONS:
        leaves_out = {1, 2, 4, 7} if option == "OWN_ONLY" else set(range(1, 8))
        plan_first = {1, 2} if option == "OWN_ONLY" else {1, 2, 3, 5, 6}
        case8 = {
            "page": no_index and not cases & leaves_out,
            "plan": no_index and not cases & plan_first,
        }
        n = 41 if option == "ALL_AGES" else len(own)
        mine = None if not own or no_index else mean(own, n)
        if cases & leaves_out or no_index:
            shared = None
        else:
            shared = mean(loose if option == "OWN_ONLY" else strict, n)
        out[option] = dict(own=mine, shared=shared, cases=cases, case8=case8)
    return out


def fifths(values, weights, cells):
    """1 is the lowest. Somebody is above a cut if the people with less hold
    at least that part of the weight. A tie with a cut stays below it."""
    out, groups = {}, {}
    for p, v in values.items():
        if v is not None:
            groups.setdefault(cells[p], {}).setdefault(v, []).append(p)
    for group in groups.values():
        total = sum(Fraction(weights[p]) for ps in group.values() for p in ps)
        below = Fraction(0)
        for value in sorted(group):
            for p in group[value]:
                out[p] = 1 + sum(5 * below >= j * total for j in range(1, 5))
            below += sum(Fraction(weights[p]) for p in group[value])
    return out
