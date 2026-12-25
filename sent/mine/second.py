"""The rules once more, age by age and in exact fractions, on random input.

Every print and every person here is invented. This reading shares no code
with the two programs. It goes through each age from 62 to 120 by itself,
where the program works with stretches of ages.
"""

import math
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction as F

SEXES = ("female", "male")
HEAD = "year,year_last,sex,age_lower,age_upper,group,share,ratio,rate,page"
BLANKS = ("", "", "-", "*", "\u2013", "-*", "*\u2212*", "0", "0.00")
DIGITS = "0123456789"
RUNS = {"main": 0, "growing": F(1, 2), "shrinking": F(-1, 2)}


# -- Invented prints -------------------------------------------------------


def draw_print(rng):
    """A print as ``{sex: {year: (last, [(low, high, {g: cell})])}}``."""
    groups = rng.choice((2, 3, 5))
    born = rng.randint(1915, 1937)
    years, year = [], rng.randint(1998, 2012)
    while year <= 2022 and len(years) < 6:
        last = min(2022, year + rng.choice((0, 0, 0, 1, 2)))
        years.append((year, last))
        year = last + rng.randint(1, 5)
    covered = max(last for _, last in years) + rng.choice((0, 0, 1))
    empty = rng.choice((0, 0.05, 0.2))
    no_size = rng.choice((0, 0.1, 0.5, 0.9))
    zero_size = rng.choice((0, 0, 0.01, 0.15))
    book = {sex: {} for sex in SEXES}
    for sex in SEXES:
        for year, last in years:
            if rng.random() < 0.1:
                continue
            bands, low = [], rng.choice((50, 55, 60, 62, 62, 62, 65))
            blank_group = rng.randint(1, groups) if rng.random() < 0.05 else 0
            sizeless = rng.random() < 0.2
            for _ in range(rng.randint(1, 7)):
                high = low + rng.choice((0, 2, 4, 4, 4, 9))
                blank_band = rng.random() < 0.12
                cells = {}
                for g in range(1, groups + 1):
                    value = f"{rng.uniform(0.3, 2.0):.2f}"
                    if blank_band or g == blank_group or rng.random() < empty:
                        value = rng.choice(BLANKS)
                    share = f"{rng.uniform(0.05, 0.6):.3f}"
                    if sizeless or rng.random() < no_size:
                        share = rng.choice(("", "", "-", "*", "\u2014*"))
                    if rng.random() < zero_size:
                        share = "0.000"
                    cells[g] = (share, value)
                bands.append((low, high, cells))
                low = high + 1 + rng.choice((0, 0, 0, 0, 0, 3, 5))
                if low > 100:
                    break
            if rng.random() < 0.7:
                low, _, cells = bands[-1]
                bands[-1] = (low, None, cells)
            book[sex][year] = (last, bands)
    return book, groups, born, covered


def text_of(rng, book, groups, born, covered, column, people, line_u, lone):
    """The copy's text: ratios, or rates or chances in their place.

    ``book`` then holds what's printed. ``line_u`` can be wrong on purpose,
    and ``lone`` puts a single 0 under ratio beside the rates.
    """
    lines = []
    for sex, years in book.items():
        for year, (last, bands) in years.items():
            for low, high, cells in bands:
                level = 0.01 * 1.08 ** (low - 50)
                for g, (share, value) in list(cells.items()):
                    nothing = not number_of(share) and not number_of(value)
                    if nothing and share != "0.000" and rng.random() < 0.5:
                        continue
                    if column != "ratio" and number_of(value):
                        q = float(value) * level
                        q = q / (1 - q / 2) if column == "rate" else q
                        value = f"{q * people:.17f}"
                        cells[g] = (share, value)
                    ratio, rate = value, ""
                    if column != "ratio":
                        ratio, rate = "0" if lone else "", value
                        lone = False
                    top = "" if high is None else high
                    lines.append(
                        f"{year},{last},{sex},{low},{top},{g},{share},"
                        f"{ratio},{rate},1"
                    )
    rng.shuffle(lines)
    u, k = ("", "") if column == "ratio" else (line_u, column)
    head = [f"T,{covered}", f"B,{born}", f"U,{u}", f"K,{k}", HEAD]
    seen = {line.split(",")[5] for line in lines}
    return "\n".join(head + lines) if len(seen) == groups else None


def read(column, line_u):
    """How a printed number becomes the value that the rules work with."""

    def value(text):
        printed = number_of(text)
        if column == "ratio" or not printed:
            return printed
        chance = printed / line_u
        if column == "rate":
            chance = chance / (1 + chance / 2)
        if chance > 1:
            raise ZeroDivisionError("a chance above 1")
        return chance

    return value


def number_of(text):
    """What a cell says, 0 for a blank."""
    return F(text) if text and text[0] in DIGITS else F(0)


# -- The rules, one age at a time ------------------------------------------


class Year:
    def __init__(self, year, last, bands, born, value):
        self.year = year
        self.low = [low for low, _, _ in bands]
        self.high = [
            max(low, min(120, last - 1 - born)) if high is None else high
            for low, high, _ in bands
        ]
        self.size = [
            {
                g: number_of(s) if s and s[0] in DIGITS else None
                for g, (s, _) in cells.items()
            }
            for _, _, cells in bands
        ]
        self.value = [
            {g: value(v) or None for g, (_, v) in cells.items()}
            for _, _, cells in bands
        ]


def near(mine, others):
    """Bands that begin at an age or before, nearest first; then later."""
    younger = [i for i, low in enumerate(others) if low <= mine]
    return younger[::-1] + [i for i, low in enumerate(others) if low > mine]


def completed(years, groups, born, early, value, ratios):
    """One sex: the years that count, with every size and value."""
    kept = []
    for year in sorted(years):
        last, bands = years[year]
        if early and last >= 2020:
            continue
        bands = [
            b for b in bands if any(number_of(v) for _, v in b[2].values())
        ]
        if all(
            any(number_of(b[2][g][1]) for b in bands)
            for g in range(1, groups + 1)
        ):
            kept.append(Year(year, last, bands, born, value))
    names = range(1, groups + 1)
    sized = all(
        any(size[g] is not None for one in kept for size in one.size)
        for g in names
    )
    full = []
    for one in kept:
        by_distance = sorted(
            kept, key=lambda other: (abs(other.year - one.year), other.year)
        )
        sizes = []
        for band, low in enumerate(one.low):
            size = {}
            for g in names:
                found = [
                    other.size[i][g]
                    for other in by_distance
                    for i in near(low, other.low)
                    if other.size[i][g] is not None
                ]
                size[g] = found[0] if sized else F(1)
            total = sum(size.values())
            sizes.append({g: size[g] / total for g in names})
        values = []
        for band, low in enumerate(one.low):
            row = dict(one.value[band])
            for g in names:
                if row[g]:
                    continue
                other = next(
                    i for i in near(low, one.low) if one.value[i][g]
                )
                both = [
                    h
                    for h in names
                    if one.value[band][h]
                    and one.value[other][h]
                    and sizes[band][h]
                ]
                if not both and not ratios:
                    raise ZeroDivisionError("nothing shows the rise")
                times = F(1)
                if both:
                    here = sum(sizes[band][h] * one.value[band][h] for h in both)
                    there = sum(
                        sizes[band][h] * one.value[other][h] for h in both
                    )
                    times = here / there
                row[g] = one.value[other][g] * times
            values.append(row)
        full.append((one, sizes, values))
    return full


def band_at(full, position, age):
    """Which printed year and which of its bands hold at an age."""
    one = full[position][0]
    # What ends before 62 only lends, unless nothing else is printed.
    usable = [i for i, high in enumerate(one.high) if high >= 62]
    is_last = position == len(full) - 1
    if not usable:
        if is_last:
            return position, len(one.high) - 1
        return band_at(full, position + 1, age)
    if age <= one.high[usable[0]]:
        return position, usable[0]
    for i in usable:
        if one.low[i] <= age <= one.high[i]:
            return position, i
    if is_last:
        return position, max(i for i in usable if one.low[i] <= age)
    return band_at(full, position + 1, age)


def expected(full, year, age, power):
    """Every group's number and size in a year at an age."""
    past = [i for i, item in enumerate(full) if item[0].year <= year]
    position, band = band_at(full, past[-1] if past else 0, age)
    size, value = full[position][1][band], full[position][2][band]
    raised = {g: float(v) ** float(power) for g, v in value.items()}
    average = math.fsum(float(size[g]) * raised[g] for g in size)
    return {
        g: (math.log(raised[g] / average), float(size[g])) for g in size
    }


def spread(table, names):
    """A table as ``{(year, sex, group, age): number}``."""
    out = {}
    for row in table[names].itertuples(index=False, name=None):
        year, sex, group, low, high, value = row
        if low > high:
            raise AssertionError("an empty stretch of ages")
        for age in range(low, high + 1):
            key = (year, sex, group, age)
            if key in out:
                raise AssertionError("an age stands twice")
            out[key] = value
    return out


def compare_table(seed):
    from populace_dynamics.mortality_ses.earnings_ratios import (
        engine_tables,
        parse_printed_copy,
        sorting_sizes,
    )

    rng = random.Random(seed)
    book, groups, born, covered = draw_print(rng)
    column = rng.choice(("ratio", "ratio", "rate", "chance"))
    people = rng.choice((1, 100, 1000, 100000))
    line_u = 1 if rng.random() < 0.1 else people
    lone = column != "ratio" and rng.random() < 0.05
    text = text_of(
        rng, book, groups, born, covered, column, people, line_u, lone
    )
    if text is None:
        return "not drawn", 0.0
    if column != "ratio" and not any(
        number_of(v) for years in book.values() for _, bands in years.values()
        for _, _, cells in bands for _, v in cells.values()
    ):
        return "not drawn", 0.0
    value = read(column, line_u)
    try:
        for years in book.values():
            for _, bands in years.values():
                for _, _, cells in bands:
                    for _, printed in cells.values():
                        value(printed)
        full = {
            early: {
                sex: completed(
                    book[sex], groups, born, early, value, column == "ratio"
                )
                for sex in SEXES
            }
            for early in (False, True)
        }
        # A lone 0 under ratio is a number, so no rate counts.
        if lone or not all(full[False].values()):
            raise ZeroDivisionError
    except ZeroDivisionError:
        try:
            engine_tables(parse_printed_copy(text, source="invented"))
        except ValueError:
            return "both refuse", 0.0
        return f"seed {seed}: only the second reading refuses", 0.0
    copy = parse_printed_copy(text, source="invented")
    tables = engine_tables(copy)
    runs = dict(RUNS)
    if all(full[True].values()):
        runs["before_pandemic"] = None
    if set(tables.coefficients) != set(runs):
        return f"seed {seed}: other runs", 0.0
    worst = 0.0
    for run, change in runs.items():
        prints = full[change is None]
        listed = {2010} | {
            item[0].year
            for sex in SEXES
            for item in prints[sex]
            if item[0].year > 2010
        }
        if change:
            listed |= set(range(max(2010, covered + 1), 2101))
        table = tables.coefficients[run]
        if set(table["year"]) != listed:
            return f"seed {seed}: {run}: other years", worst
        some = {y for y in listed if y <= covered + 1 or y in (2051, 2100)}
        table = table[
            (table["dimension"] == "lifetime_earnings")
            & table["year"].isin(some)
        ]
        ages = ["age_lower", "age_upper"]
        got = spread(
            table, ["year", "sex", "category", *ages, "log_relative_risk"]
        )
        sizes = tables.sizes[run]
        sizes = spread(
            sizes[sizes["year"].isin(some)],
            ["year", "sex", "group", *ages, "size"],
        )
        count = len(some) * 2
        if (len(got), len(sizes)) != (
            count * (groups + 1) * 121,
            count * groups * 59,
        ):
            return f"seed {seed}: {run}: other cells", worst
        for year in some:
            power = 1 + (change or 0) * F(max(0, year - covered), 2100 - covered)
            for sex in SEXES:
                for age in range(62, 121):
                    for g, (number, size) in expected(
                        prints[sex], year, age, power
                    ).items():
                        key = (year, sex, str(g), age)
                        miss = max(
                            abs(got[key] - number), abs(sizes[key] - size)
                        )
                        worst = max(worst, miss)
                        if miss > 1e-9:
                            return f"seed {seed}: {run}: {key}", worst
                if any(got[year, sex, str(g), 61] for g in range(1, groups + 1)):
                    return f"seed {seed}: a number below 62", worst
    # The sizes that cut the ranked lists.
    ours = {
        (year, sex, group): share
        for year, sex, group, share in sorting_sizes(copy).itertuples(
            index=False, name=None
        )
    }
    theirs = {}
    for sex in SEXES:
        for one, size, _ in full[False][sex]:
            reach = [i for i, high in enumerate(one.high) if high >= 62]
            band = reach[0] if reach else len(one.high) - 1
            for g, share in size[band].items():
                theirs[one.year, sex, str(g)] = float(share)
    if set(ours) != set(theirs) or any(
        abs(ours[key] - theirs[key]) > 1e-12 for key in ours
    ):
        return f"seed {seed}: other sizes for sorting", worst
    return "same", worst


# -- Sorting ---------------------------------------------------------------


def draw_people(rng):
    people = []
    for number in range(rng.choice((60, 200, 500))):
        born = rng.randint(1912, 1962)
        if rng.random() < 0.5:
            born = rng.choice((1947, 1948, 1949, 1950))
        people.append(
            {
                "person_id": number * 7 % 1009,
                "birth_year": born,
                "sex": rng.choice(SEXES),
                "aime": rng.choice((None, *[rng.randint(1, 60) * 100.0] * 9)),
                "insured": rng.choice((None, False, *[True] * 12)),
                "disability": rng.choice((None, True, *[False] * 12)),
                "uncovered_pension": rng.choice((None, True, *[False] * 9)),
                "totalization": rng.choice((None, True, *[False] * 20)),
                "weight": float(rng.choice((1, 1, 1, 2, 5))),
                "joins": rng.choice((0, 0, 0, 0, 2012, 2014)),
                "dies": rng.choice((9999, 9999, 9999, 2012, 2013, 2015)),
            }
        )
    return people


def draw_sizes(rng):
    groups = rng.choice((2, 5))
    out = {}
    for sex in SEXES:
        for year in sorted(rng.sample(range(2004, 2021), 4)):
            parts = [rng.randint(1, 9) for _ in range(groups)]
            out[sex, year] = [F(part, sum(parts)) for part in parts]
    return out


def can_rank(p):
    return (
        p["insured"] is True
        and p["disability"] is False
        and p["aime"] is not None
        and p["birth_year"] >= 1917
        and p["uncovered_pension"] is not True
        and p["totalization"] is not True
    )


def why(p):
    """The first reason, in the order of the rule; empty if ranked."""
    if p["insured"] is False:
        return "not insured at 62"
    if p["disability"] is True:
        return "disability benefit by 62"
    if p["birth_year"] < 1917:
        return "born before 1917"
    if None in (p["insured"], p["disability"], p["aime"]):
        return "unknown"
    if p["totalization"] is True:
        return "totalization agreement"
    if p["uncovered_pension"] is True:
        return "pension from uncovered work"
    return ""


def sort_year(people, year, sizes, wages, group, lists):
    """Everybody who is 62 for the first time gets a group, for life."""
    here = [
        p
        for p in people
        if p["joins"] <= year < p["dies"] and p["birth_year"] + 63 <= year
    ]
    new = [p for p in here if p["person_id"] not in group]
    ranked = [
        p for p in here if can_rank(p) and group.get(p["person_id"]) != "none"
    ]
    given = {p["person_id"]: "none" for p in new}

    def key(p, indexed):
        wage = F(wages[p["birth_year"] + 60]) if indexed else 1
        return F(p["aime"]) / wage, p["person_id"]

    for p in [p for p in new if can_rank(p)]:
        born, sex = p["birth_year"], p["sex"]
        joins_a_list = (born, sex) in lists and lists[born, sex][2] < year
        if (born, sex) not in lists:
            pool = [q for q in ranked if q["sex"] == sex]
            chosen = [q for q in pool if q["birth_year"] == born]
            distance, indexed = 1, False
            for distance in range(1, 60):
                for other in (born - distance, born + distance):
                    more = [q for q in pool if q["birth_year"] == other]
                    if len(chosen) < 50 and more:
                        chosen, indexed = chosen + more, True
            members = [(key(q, indexed), F(q["weight"])) for q in chosen]
            lists[born, sex] = (members, indexed, year)
        members, indexed, _ = lists[born, sex]
        mine = key(p, indexed)
        below = sum(w for k, w in members if k < mine)
        if not joins_a_list:
            below += F(p["weight"]) / 2
        place = below / sum(w for _, w in members)
        printed = min(
            (y for s, y in sizes if s == sex),
            key=lambda y: (abs(y - born - 62), y),
        )
        cut, name = F(0), 1
        for g, size in enumerate(sizes[sex, printed][:-1], 2):
            cut += size
            if place >= cut - F(1, 10**9):
                name = g
        given[p["person_id"]] = str(name)
    group.update(given)


def compare_sorting(seed):
    import pandas as pd

    from populace_dynamics.mortality_ses.earnings_groups import rank_people

    rng = random.Random(seed)
    people, sizes = draw_people(rng), draw_sizes(rng)
    wages = {
        year: round(1000 * 1.04 ** (year - 1960), 2)
        for year in range(1960, 2061)
    }
    table = pd.DataFrame(
        [
            (year, sex, str(g), float(size))
            for (sex, year), parts in sizes.items()
            for g, size in enumerate(parts, 1)
        ],
        columns=["year", "sex", "group", "size"],
    )
    group, lists, before = {}, {}, None
    for year in range(2010, 2018):
        sort_year(people, year, sizes, wages, group, lists)
        rows = [p for p in people if p["joins"] <= year]
        rng.shuffle(rows)
        frame = pd.DataFrame(rows)
        frame["alive"] = frame["dies"] > year
        before = rank_people(
            frame.drop(columns=["joins", "dies"]),
            year,
            sizes=table,
            wages=wages,
            before=before,
        )
        ours = before.assigned["group"].to_dict()
        if ours != group:
            other = sorted(
                i for i in set(ours) | set(group)
                if ours.get(i) != group.get(i)
            )
            return f"seed {seed}: {year}: {len(other)} people differ", 0.0
        reasons = before.assigned["reason"].to_dict()
        told = {p["person_id"]: why(p) for p in people}
        if any(told[i] != reason for i, reason in reasons.items()):
            return f"seed {seed}: {year}: other reasons", 0.0
    return "same", 0.0


def main():
    from collections import Counter

    for name, check, count in (
        ("prints", compare_table, int(sys.argv[1])),
        ("crowds", compare_sorting, int(sys.argv[2])),
    ):
        with ProcessPoolExecutor(4) as pool:
            found = list(pool.map(check, range(count), chunksize=10))
        short = ("same", "both refuse", "not drawn")
        print(name, dict(Counter(
            what if what in short else "DIFFERENT" for what, _ in found
        )), "largest miss", max(miss for _, miss in found))
        for what, _ in [f for f in found if f[0] not in short][:12]:
            print("  ", what)


if __name__ == "__main__":
    sys.exit(main())
