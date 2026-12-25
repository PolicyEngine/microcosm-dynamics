"""Hand-made people for the projection from 2024. Everybody is invented.

:func:`worked_example` holds families whose amounts to 2027 can be worked out
by hand, with increases of 2, 3 and 5 percent for December 2024, 2025 and
2026. :data:`DEATHS` lists who dies, by year. Two more things happen to them,
and the caller's chances have to say so: Dora, 62 at the end of 2025, and
Frank, 50 by then, recover in 2026, and in the same year Ines loses the
husband to whom she isn't linked. :func:`near_full_age` holds disabled people
who reach full retirement age in 2025, 2026 and 2027.
"""

from __future__ import annotations

import pandas as pd

from populace_dynamics.from_2024.care import with_care
from populace_dynamics.from_2024.columns import as_table

__all__ = ["DEATHS", "NUMBERS", "near_full_age", "worked_example"]

# Household, name, year of birth, sex and marital status, then the cells that
# aren't the usual ones. The two of a "couple" are each other's spouse.
_PEOPLE = """
 1 Ada   1951 female couple        dependents=700
 1 Bert  1949 male   couple        retirement=1600 factor=0.8
 2 Carl  1959 male   couple        disability=1500
 2 Cora  1962 female couple
 3 Dora  1963 female couple        disability=900
 3 Dirk  1950 male   couple        retirement=1300
 4 Finn  2012 male   never_married dependents=400
 4 Frank 1975 male   couple        disability=1600
 4 Fay   1977 female couple        dependents=400 carer_of=Finn
 5 Gail  1980 female widowed       survivors=900 carer_of=Gwen
 5 Gwen  2016 female never_married survivors=900
 5 Gus   2014 male   never_married survivors=900
 5 Gabe  2007 male   never_married survivors=900
 6 Hugo  1934 male   couple        retirement=2000
 6 Hilda 1958 female couple
 7 Ines  1948 female separated     dependents=650
 8 Ivo   1946 male   separated     retirement=1500
 9 Jo    1945 female widowed       retirement=900 factor=0.9 survivors=400
10 Edna  1962 female couple        retirement=1100 factor=0.7
10 Edgar 1950 male   couple        retirement=1300
11 Lena  1969 female widowed       survivors=800 reports_disability=1
11 Leo   2010 male   never_married
12 Wilma 1966 female couple
12 Walt  1950 male   couple        retirement=1500
"""
_NEAR_FULL_AGE = """
1 Mary  1958 female divorced disability=1000
2 Mike  1959 male   divorced disability=1000
3 Nora  1960 female divorced disability=1000
4 Neil  1961 male   divorced disability=1000
"""
_KINDS = ("retirement", "disability", "survivors", "dependents")

#: The ``person_id`` of everybody in the worked example.
NUMBERS = {
    line.split()[1]: number
    for number, line in enumerate(_PEOPLE.strip().splitlines(), start=1)
}
#: Who dies in the worked example, by year.
DEATHS = {
    2025: [NUMBERS[n] for n in "Ada Bert Dirk Gwen Edgar Walt".split()],
    2026: [NUMBERS["Hugo"]],
    2027: [NUMBERS["Carl"]],
}


def _cells(number: int, line: str) -> dict[str, object]:
    """One person's cells for 2024, without the spouse's number and record."""
    home, _, born, sex, status, *others = line.split()
    given = dict(cell.split("=") for cell in others)
    paid = {kind: float(given.get(kind, 0)) for kind in _KINDS}
    own = paid["retirement"] + paid["disability"]
    age, factor = 2024 - int(born), float(given.get("factor", 1))
    if paid["survivors"] + paid["dependents"] == 0:
        role = "none"
    elif age < 18:
        role = "child"
    else:
        role = "carer" if "carer_of" in given else "adult"
    worker = "none"
    if own:
        worker = "retired" if paid["retirement"] else "disabled"
        worker += "_worker"
    return {
        "person_id": number,
        "household_id": int(home),
        "year": 2024,
        "age": age,
        "birth_year": int(born),
        "sex": sex,
        "weight": 1.0,
        "earnings": 0.0,
        "marital_status": (
            "married" if status in ("couple", "separated") else status
        ),
        "no_link_reason": "separated" if status == "separated" else None,
        **{f"monthly_{kind}": amount for kind, amount in paid.items()},
        "family_role": role,
        "worker_type": worker,
        "full_benefit": own / factor if own else None,
        "claim_factor": factor if own else None,
        "cut_by_earnings_test": False,
        "claimed": paid["retirement"] > 0
        or (paid["dependents"] > 0 and age >= 62),
        "claim_at_fra": False,
        "claim_state": "paid" if own else "never" if age >= 70 else "not_yet",
        "di_entitled": paid["disability"] > 0,
        "di_converted": False,
        "di_event": "opening",
        "reports_disability": "reports_disability" in given,
        "source_year": 2024,
        "two_benefits_possible": False,
        "support_clone_index": 0,
    }


def _table(people: str) -> pd.DataFrame:
    lines = people.strip().splitlines()
    rows = [_cells(number, line) for number, line in enumerate(lines, start=1)]
    couples: dict[str, list[dict]] = {}
    for line, row in zip(lines, rows, strict=True):
        if "couple" in line.split():
            couples.setdefault(row["household_id"], []).append(row)
    for one, other in couples.values():
        one["spouse_person_id"] = other["person_id"]
        other["spouse_person_id"] = one["person_id"]
    return as_table(with_care(as_table(pd.DataFrame(rows))))


def worked_example() -> pd.DataFrame:
    """The families in December 2024, without the partners' records.

    Ines and Ivo are married and separated, and each has a home.
    """
    return _table(_PEOPLE)


def near_full_age() -> pd.DataFrame:
    """Disabled people born in 1958, 1959, 1960 and 1961.

    Full retirement age is 66 years and 8 months, 66 and 10 months, and 67
    for the last two, 42 U.S.C. 416(l). With birthdays in July they reach it
    in March 2025, May 2026, July 2027 and July 2028.
    """
    return _table(_NEAR_FULL_AGE)
