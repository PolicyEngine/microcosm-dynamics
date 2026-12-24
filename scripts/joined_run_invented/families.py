"""The invented families, wages, increases and laws. Nothing here is real."""

from __future__ import annotations

from dataclasses import replace

import pandas as pd
from joined_run_invented.book import TABLES, Lives, month

from populace_dynamics.ss.params import SSAParameters

FAMILIES = {
    1: (
        "a couple, both born in 1965 or later; he claims at 64 years and 3"
        " months, she at 66"
    ),
    2: "a divorced pair, married for 183 months; both are alive",
    3: "a divorced pair like family 2, except for his career",
    4: "a divorced pair, married for 179 months; he claims and then dies",
    5: "a divorced pair like family 4, except for his career",
    6: (
        "a father whose child is born in 2026; he is then disabled,"
        " divorced, remarried and dies (61 father, 62 first wife, 63 child,"
        " 64 second wife)"
    ),
    7: "a disabled worker born in 1965 and his wife",
    8: "a widow with two children; the father died in 2023",
    9: "a couple and their child; she is disabled, he claims at 63",
    10: "a couple; he has worked for 8 years only and isn't insured",
    11: "a couple, both born in 1958; he claims at 63 and dies in 2031",
}
#: The yearly loop plans claims in whole years, so it can't write this one.
BOOK_ONLY = 1

# person: born, sex, parents, death, award, planned claim age in months
_PEOPLE = {
    11: ((1965, 3), "male", None, None, None, 771),
    12: ((1966, 8), "female", None, None, None, 792),
    21: ((1959, 2), "male", None, None, None, 756),
    22: ((1962, 5), "female", None, None, None, 768),
    31: ((1959, 2), "male", None, None, None, 756),
    32: ((1962, 5), "female", None, None, None, 768),
    41: ((1957, 9), "male", None, (2025, 11), None, 792),
    42: ((1964, 3), "female", None, None, None, 792),
    51: ((1957, 9), "male", None, (2025, 11), None, 792),
    52: ((1964, 3), "female", None, None, None, 792),
    61: ((1980, 7), "male", None, (2033, 8), (2028, 9), 804),
    62: ((1982, 10), "female", None, None, None, 804),
    63: ((2026, 5), "female", (62, 61), None, None, None),
    64: ((1973, 2), "female", None, None, None, 804),
    71: ((1965, 6), "male", None, None, (2022, 9), 780),
    72: ((1967, 4), "female", None, None, None, 744),
    81: ((1981, 11), "male", None, (2023, 8), None, None),
    82: ((1984, 1), "female", None, None, None, 804),
    83: ((2012, 9), "male", (82, 81), None, None, None),
    84: ((2018, 3), "female", (82, 81), None, None, None),
    91: ((1964, 3), "male", None, None, None, 756),
    92: ((1971, 6), "female", None, None, (2022, 8), 804),
    93: ((2011, 9), "male", (92, 91), None, None, None),
    101: ((1962, 7), "male", None, None, None, 768),
    102: ((1960, 4), "female", None, None, None, 780),
    111: ((1958, 4), "male", None, (2031, 7), None, 756),
    112: ((1958, 11), "female", None, None, None, 804),
}
_MARRIAGES = [
    (11, 12, (1990, 6), None, ""),
    (21, 22, (1986, 6), (2001, 9), "divorce"),
    (31, 32, (1986, 6), (2001, 9), "divorce"),
    (41, 42, (1988, 5), (2003, 4), "divorce"),
    (51, 52, (1988, 5), (2003, 4), "divorce"),
    (61, 62, (2012, 6), (2030, 4), "divorce"),
    (61, 64, (2031, 4), (2033, 8), "death"),
    (71, 72, (1994, 9), None, ""),
    (81, 82, (2009, 5), (2023, 8), "death"),
    (91, 92, (2003, 10), None, ""),
    (101, 102, (1987, 8), None, ""),
    (111, 112, (1983, 4), (2031, 7), "death"),
]
# person: first and last year with pay, pay in the first year as a share of
# the wage index, and what that share gains each year
_PAY = {
    11: (1987, 2028, 1.10, 0.006),
    12: (1994, 2031, 0.24, 0.001),
    21: (1981, 2021, 1.40, 0.008),
    22: (1986, 2025, 0.18, 0.002),
    31: (1981, 2021, 0.95, 0.004),
    32: (1986, 2025, 0.18, 0.002),
    41: (1980, 2022, 1.30, 0.007),
    42: (1991, 2029, 0.25, 0.003),
    51: (1980, 2022, 0.80, 0.002),
    52: (1991, 2029, 0.25, 0.003),
    61: (2003, 2027, 0.90, 0.015),
    62: (2005, 2034, 0.70, 0.005),
    63: (2048, 2060, 0.55, 0.004),
    64: (1996, 2034, 0.50, 0.004),
    71: (1988, 2021, 0.85, 0.005),
    72: (1997, 2028, 0.15, 0.001),
    81: (2004, 2022, 0.75, 0.020),
    82: (2009, 2034, 0.35, 0.010),
    83: (2034, 2060, 0.45, 0.006),
    84: (2040, 2060, 0.65, 0.007),
    91: (1988, 2026, 0.72, 0.003),
    92: (1994, 2021, 0.88, 0.006),
    93: (2033, 2060, 0.40, 0.010),
    101: (1985, 1992, 0.60, 0.010),
    102: (1983, 2024, 0.62, 0.002),
    111: (1981, 2020, 1.15, 0.004),
    112: (1984, 2016, 0.20, 0.001),
}
# person: the year from which they live in another home than their family's
# first one, and its number
_MOVES = {
    21: [(2025, 522)],
    31: [(2025, 532)],
    41: [(2025, 542)],
    51: [(2025, 552)],
    61: [(2030, 562)],
    64: [(2025, 563), (2031, 562)],
}

# family, laws, year, month
_ASKED = [
    (1, ("today", "changed"), 2031, 12),
    (1, ("today", "changed"), 2034, 10),
    (2, ("today",), 2027, 8),
    (2, ("today",), 2033, 12),
    (3, ("today",), 2028, 1),
    (3, ("today",), 2032, 12),
    (4, ("today",), 2028, 6),
    (4, ("today",), 2032, 12),
    (5, ("today",), 2029, 12),
    (5, ("today",), 2033, 4),
    (6, ("today",), 2029, 12),
    (6, ("today",), 2034, 10),
    (7, ("today", "changed"), 2032, 1),
    (7, ("today", "changed"), 2034, 6),
    (8, ("today",), 2027, 12),
    (8, ("today",), 2031, 6),
    (9, ("today",), 2028, 6),
    (9, ("today",), 2031, 12),
    (10, ("today",), 2027, 12),
    (10, ("today",), 2033, 6),
    (11, ("today", "changed"), 2027, 3),
    (11, ("today", "changed"), 2033, 12),
]


#: 42 U.S.C. 402(w)(6), by the year in which a person turns 62: 1/12 of 1
#: percent for each month before 1979, 1/4 from 1979 to 1986, then 1/24 more
#: in every odd year, and 2/3 from 2005 on. Here by year of birth, for a year.
CREDITS = [
    (1900, 0.01),
    (1917, 0.03),
    (1925, 0.035),
    (1927, 0.04),
    (1929, 0.045),
    (1931, 0.05),
    (1933, 0.055),
    (1935, 0.06),
    (1937, 0.065),
    (1939, 0.07),
    (1941, 0.075),
    (1943, 0.08),
]


def wage_index(year: int) -> float:
    return 2800 * 1.04 ** (year - 1951)


def todays_law() -> SSAParameters:
    """Invented wages with the full retirement ages of 42 U.S.C. 416(l)."""
    return SSAParameters(
        nawi={year: wage_index(year) for year in range(1951, 2061)},
        wage_base={1951: 1e9},
        pia_factors=(0.9, 0.32, 0.15),
        fra_months_by_birth_year=[
            (1900, 780),
            (1938, 782),
            (1939, 784),
            (1940, 786),
            (1941, 788),
            (1942, 790),
            (1943, 792),
            (1955, 794),
            (1956, 796),
            (1957, 798),
            (1958, 800),
            (1959, 802),
            (1960, 804),
        ],
        early_monthly_rates=(5 / 900, 5 / 1200),
        early_first_bracket_months=36,
        delayed_credit_by_birth_year=CREDITS,
        pe_us_revision="INVENTED DATA - NOT A COMPARISON",
    )


def changed_law() -> SSAParameters:
    """Full retirement age 66 for everybody born in 1965 or later."""
    law = todays_law()
    ages = [*law.fra_months_by_birth_year, (1965, 792)]
    return replace(law, fra_months_by_birth_year=ages)


def increases(last: int = 2034) -> dict[int, float]:
    """The percent by which benefits rise in December of each year."""
    return {year: 2.0 for year in range(1983, last + 1)}


def _table(name: str, rows: list) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=list(TABLES[name])).astype(TABLES[name])


def _pay(person: int, year: int) -> float:
    first, last, share, step = _PAY[person]
    if not first <= year <= last:
        return 0.0
    return float(round(wage_index(year) * (share + step * (year - first))))


def invented_lives(last: int = 2034) -> Lives:
    """The eleven families up to December of the year ``last``."""
    people, marriages, careers, homes = [], [], [], []
    for person, (born, sex, parents, death, award, plan) in _PEOPLE.items():
        dates = [None if d is None else month(*d) for d in (death, award)]
        ids = parents or (None, None)
        people.append((person, month(*born), sex, 1.0, *ids, *dates, plan))
        end = last if death is None else death[0] - 1
        for year in range(born[0] + 22, end + 1):
            careers.append((person, year, _pay(person, year)))
        for year in range(max(2025, born[0]), end + 1):
            moves = [n for y, n in _MOVES.get(person, []) if y <= year]
            home = moves[-1] if moves else 501 + person // 10 * 10
            homes.append((person, year, home))
    for one, other, start, end, ended in _MARRIAGES:
        dates = (month(*start), None if end is None else month(*end))
        marriages.append((one, other, *dates, ended))
        marriages.append((other, one, *dates, ended))
    return Lives(
        people=_table("people", people),
        marriages=_table("marriages", marriages),
        careers=_table("careers", careers),
        homes=_table("homes", homes),
        known_through=month(last, 12),
    )


def questions() -> pd.DataFrame:
    """One person's month under one law: each family member then living."""
    rows = []
    for family, laws, year, number in _ASKED:
        asked = month(year, number)
        for law in laws:
            for person, (born, _, _, death, _, _) in _PEOPLE.items():
                alive = month(*born) <= asked and (
                    death is None or asked < month(*death)
                )
                if person // 10 == family and alive:
                    rows.append((len(rows) + 1, family, law, asked, person))
    names = ["question", "family", "law", "month", "person_id"]
    return pd.DataFrame(rows, columns=names)
