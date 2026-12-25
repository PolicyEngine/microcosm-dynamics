"""Both programs and my own reading on prints drawn at random."""

import sys
import time
from collections import Counter
from multiprocessing import Pool

from prints import draw
from tools import (
    OTHER, RUNS, SEXES, YEARS, E, G, Kept, R, attempt, first_copy,
    mine_as_array, np, spread, spread_sizes,
)

SAME = 1e-9
TURNED = (1979, 1994, 2002, 2006, 2009, 2010, 2012, 2014, 2017, 2021, 2024)


def years_for(run, last):
    """Every year in which something can change, and some after."""
    if run in ("growing", "shrinking"):
        near = {last - 1, last, last + 1, last + 2, 2037, 2050, 2099, 2100}
        return sorted({y for y in near if 2010 <= y <= 2100} | {2010, 2013})
    return [*range(2010, 2031), 2100]


def years_as_listed(text, tables):
    """2010, each later printed year of either sex and, where the ratios
    grow or shrink, every year after the study's last."""
    reading = Kept(text)
    for run, table in tables.items():
        years = {2010} | {
            p["year"]
            for sex in SEXES
            for p in reading.prints(sex, run)
            if p["year"] > 2010
        }
        if run in ("growing", "shrinking"):
            years |= set(range(max(2010, reading.T + 1), 2101))
        if set(table["year"]) != years:
            return False
    return True


def first(text):
    copy = first_copy(text)
    made = R.engine_tables(copy)
    n = len(copy.groups)
    printed = G._printed_sizes(R.sorting_sizes(copy))
    listed, _ = attempt(lambda: years_as_listed(text, made.coefficients))
    return {
        "listed": listed is not False,
        "numbers": {r: spread(t, n) for r, t in made.coefficients.items()},
        "sizes": {r: spread_sizes(t, n) for r, t in made.sizes.items()},
        "cuts": np.array(
            [
                [G._cuts(printed[sex], turned - 62) for turned in TURNED]
                for sex in SEXES
            ]
        ),
    }


def second(text):
    copy = E.read_copy(text)
    target = E.build_target(copy)
    at = E.youngest_band_sizes(copy)
    return {
        "numbers": {r: np.log(t.ratio) for r, t in target.items()},
        "sizes": {r: t.size for r, t in target.items()},
        "cuts": np.array(
            [
                [np.cumsum(at(sex, turned))[:-1] for turned in TURNED]
                for sex in SEXES
            ]
        ),
    }


def third(text, runs=RUNS, short=False, **choices):
    reading = Kept(text, **choices)
    out = {"numbers": {}, "sizes": {}, "asked": runs}
    for run in runs:
        years = years_for(run, reading.T)
        if short:
            years = [y for y in years if y <= 2024]
        numbers = mine_as_array(reading, run, years)
        if numbers is None:
            continue
        out["numbers"][run] = years, numbers
        if short:
            continue
        sizes = np.full((3, 2, 121, reading.G), np.nan)
        for y, year in enumerate((2010, 2016, 2100)):
            for s, sex in enumerate(SEXES):
                rows = reading.sizes_in_force(run, year, sex)
                for age, row in rows.items():
                    sizes[y, s, age] = [float(x) for x in row]
                sizes[y, s, :62] = sizes[y, s, 62]
        out["sizes"][run] = sizes
    cuts = []
    for sex in SEXES:
        rows = []
        for turned in TURNED:
            row = [float(x) for x in reading.cut_sizes(sex, turned)]
            rows.append(np.cumsum(row)[:-1])
        cuts.append(rows)
    out["cuts"] = np.array(cuts)
    return out


def off(program, mine):
    """The largest difference between a program and my reading."""
    for run in mine["asked"]:
        if (run in program["numbers"]) != (run in mine["numbers"]):
            return float("inf")
    worst = np.abs(program["cuts"] - mine["cuts"]).max()
    for run, (years, numbers) in mine["numbers"].items():
        at = [y - 2010 for y in years]
        gap = np.abs(program["numbers"][run][at] - numbers).max()
        worst = max(worst, gap)
    for run, sizes in mine["sizes"].items():
        theirs = program["sizes"][run][[0, 6, 90]].copy()
        theirs[:, :, :62] = theirs[:, :, [62]]
        worst = max(worst, np.abs(theirs - sizes).max())
    return float(worst)


def apart(one, two):
    """The two programs against each other, every year, sex and age."""
    if set(one["numbers"]) != set(two["numbers"]):
        return float("inf")
    worst = np.abs(one["cuts"] - two["cuts"]).max()
    for run in one["numbers"]:
        gap = np.abs(one["numbers"][run] - two["numbers"][run]).max()
        size = np.abs(one["sizes"][run] - two["sizes"][run])[:, :, 62:].max()
        worst = max(worst, gap, size)
    return float(worst)


def one_print(seed):
    text, tags = draw(seed)
    a, ea = attempt(lambda: first(text))
    b, eb = attempt(lambda: second(text))
    c, ec = attempt(lambda: third(text))
    out = {"seed": seed, "tags": tags, "says": (ea, eb, ec), "alt": {}}
    out["listed"] = a is None or a["listed"]
    out["pairs"] = {
        "1-2": agree(a, b, apart),
        "1-mine": agree(a, c, off),
        "2-mine": agree(b, c, off),
    }
    # Where would the other reading of the words show in this print?
    plain, _ = attempt(lambda: third(text, ("main", "before_pandemic"), True))
    for name, other in OTHER.items():
        d, ed = attempt(
            lambda: third(
                text, ("main", "before_pandemic"), True, **{name: other}
            )
        )
        if (d is None) != (plain is None) or (
            d is not None and not same_short(d, plain)
        ):
            out["alt"][name] = (
                "stops" if d is None else "differs",
                agree(a, d, off),
                agree(b, d, off),
                ed,
            )
    return out


def same_short(d, plain):
    if set(d["numbers"]) != set(plain["numbers"]):
        return False
    gap = np.abs(d["cuts"] - plain["cuts"]).max()
    for run, (_, numbers) in d["numbers"].items():
        gap = max(gap, np.abs(numbers - plain["numbers"][run][1]).max())
    return gap <= SAME


def why_not(said):
    """The first words of a refusal, without its place in the print."""
    said = said.partition(": ")[2]
    for word, short in (
        ("chance above 1", "a chance above 1"),
        ("in full for sex", "a sex without a print"),
        ("every group prints", "a sex without a print"),
        ("a sex without a print", "a sex without a print"),
        ("add to zero", "sizes add to 0"),
        ("add up to nothing", "sizes add to 0"),
        ("add to 0", "sizes add to 0"),
    ):
        if word in said:
            return short
    return said[:70] or "an assertion"


def agree(x, y, by):
    if x is None and y is None:
        return 0.0
    if x is None or y is None:
        return float("inf")
    return by(x, y)


def main():
    begin, end, limit = int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
    start, count = time.time(), Counter()
    tags, stops, alt = Counter(), Counter(), Counter()
    worst, odd, done, where = 0.0, [], 0, {}
    with Pool(int(sys.argv[4])) as pool:
        for r in pool.imap_unordered(one_print, range(begin, end)):
            done += 1
            tags.update(r["tags"])
            count["the wrong years are listed"] += not r["listed"]
            size = max(r["pairs"].values())
            refused = [bool(x) for x in r["says"]]
            if size <= SAME:
                count["all refuse" if all(refused) else "all alike"] += 1
                worst = max(worst, size)
                if all(refused):
                    stops[tuple(why_not(x) for x in r["says"])] += 1
            else:
                count["different"] += 1
                for pair, x in r["pairs"].items():
                    count[f"  {pair} apart"] += x > SAME
                odd.append(r)
            for name, (kind, one, two, _) in r["alt"].items():
                alt[name, "the print tells them apart"] += 1
                alt[name, "first follows the other reading"] += one <= SAME
                alt[name, "second follows the other reading"] += two <= SAME
                where.setdefault(name, []).append(r["seed"])
            if time.time() - start > limit:
                pool.terminate()
                break
    print("prints", done, "from seed", begin, "seconds",
          round(time.time() - start))
    print(dict(count), "| largest difference where alike", worst)
    print("why all refuse:")
    for reasons, n in stops.most_common():
        print("  ", n, reasons)
    print("awkward:", dict(sorted(tags.items(), key=lambda x: -x[1])))
    for key, n in sorted(alt.items()):
        print("other reading:", *key, n)
    for name, seeds in where.items():
        print("  seeds", name, sorted(seeds)[:12])
    print(len(odd), "different ones:")
    kinds = Counter()
    for r in sorted(odd, key=lambda r: r["seed"]):
        says = tuple(x[:95] for x in r["says"])
        fits = {
            name: (one <= SAME, two <= SAME)
            for name, (_, one, two, _) in r["alt"].items()
            if one <= SAME or two <= SAME
        }
        kind = (says, tuple(sorted(fits.items())))
        kinds[kind] += 1
        if kinds[kind] <= 4:
            pairs = {k: f"{x:.3g}" for k, x in r["pairs"].items()}
            print(r["seed"], pairs, says, "other readings that fit:", fits)
    print("kinds:")
    for kind, n in kinds.most_common():
        print(" ", n, kind)


if __name__ == "__main__":
    main()
