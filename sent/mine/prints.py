"""Awkward prints drawn at random. Every number in them is invented."""

import math
import random

HEAD = "year,year_last,sex,age_lower,age_upper,group,share,ratio,rate,page"
SEXES = ("female", "male")


def chance_of(ratio, age):
    return min(0.93, 0.009 * math.exp(0.088 * (age - 60)) * ratio)


def bands_from(rng, oldest, start):
    """First and last age of each band; the last one may be open."""
    out, low = [], start
    stop = oldest + rng.choice([-12, -6, -2, -1, 0, 0, 0, 1, 4, 9])
    while True:
        high = low + rng.choice([1, 2, 3, 5, 5, 5, 5, 5, 8, 10]) - 1
        if high >= stop or len(out) == 9:
            open_top = rng.random() < 0.65
            out.append((low, None if open_top else high))
            return out
        out.append((low, high))
        low = high + 1
        if rng.random() < 0.05:
            low += rng.choice([1, 3, 5])  # ages that no row covers


def draw(seed):
    """One print as text, and the names of what is awkward in it."""
    rng = random.Random(f"awkward {seed}")
    tags = set()

    def sometimes(chance, tag):
        yes = rng.random() < chance
        if yes:
            tags.add(tag)
        return yes

    groups = rng.choice([2, 3, 4, 5, 5, 5, 5, 6, 10])
    born = rng.choice([1915, 1924, 1931, 1931, 1931, 1935, 1945])
    year = rng.choice([1996, 2001, 2004, 2007, 2009, 2010, 2010, 2011, 2015])
    years = []
    for _ in range(rng.choice([1, 2, 3, 3, 4, 5, 6])):
        last = year + rng.choice([0, 0, 0, 0, 1, 2, 4])
        years.append((year, last))
        if last > year and sometimes(0.15, "years that overlap"):
            year += 1
        else:
            year = last + rng.choice([1, 1, 2, 2, 3, 4, 5])
    covered = max(last for _, last in years) + rng.choice([0, 0, 0, 1, 3])

    holds = rng.choice(
        ["ratio", "ratio", "ratio and rate", "ratio and rate", "rate", "rate"]
    )
    kind = rng.choice(["rate", "chance"])
    unit = rng.choice([1, 100, 1000, 100000])
    if holds == "ratio":
        if sometimes(0.03, "U and K filled without a rate"):
            top = str(unit), kind
        else:
            top = "", ""
    else:
        top = str(unit), kind
        tags.add(f"{holds}: {kind}")
    one_sex_ratio = holds == "ratio and rate" and sometimes(
        0.06, "ratios for one sex only"
    )
    p_blank = rng.choice([0, 0.03, 0.1, 0.2, 0.35])
    p_size = rng.choice([0, 0, 0.08, 0.3, 0.6])
    never_sized = (
        rng.randrange(groups)
        if sometimes(0.05, "a group without a size in any year")
        else None
    )
    percent = sometimes(0.25, "sizes in percent")
    same_bands = rng.random() < 0.4
    start_for_all = rng.choice([55, 60, 60, 62, 62, 62, 65])

    rows = []
    for sex in SEXES:
        level = [rng.uniform(0.45, 1.8) for _ in range(groups)]
        for n, (first, last) in enumerate(years):
            if len(years) > 1 and sometimes(0.08, "a year for one sex only"):
                continue
            if (
                sex == "male"
                and last > first
                and sometimes(0.1, "another last year for men")
            ):
                last -= 1
            oldest = last - 1 - born
            start = (
                start_for_all
                if same_bands
                else rng.choice([50, 57, 60, 60, 62, 62, 62, 62, 65, 67])
            )
            bands = bands_from(rng, oldest, start)
            if any(h is not None and h < 62 for _, h in bands):
                tags.add("a band that ends before 62")
            if any(b[0] - a[1] > 1 for a, b in zip(bands, bands[1:])):
                tags.add("ages without a row")
            if bands[-1][1] is None and bands[-1][0] > oldest:
                tags.add("an open band beyond the oldest")
            no_sizes = sometimes(0.12, "a year without sizes")
            gone = (
                rng.randrange(groups)
                if n and sometimes(0.06, "a year that lacks a group")
                else None
            )
            quiet = (  # one group blank in several bands in a row
                (rng.randrange(groups), rng.randrange(len(bands)))
                if len(bands) > 3 and sometimes(0.2, "a group blank for long")
                else None
            )
            for b, (low, high) in enumerate(bands):
                blank_band = rng.random() < 0.09
                if blank_band:
                    tags.add(
                        "a blank band at the top"
                        if b == len(bands) - 1
                        else "a blank band"
                    )
                weights = [rng.uniform(0.5, 1.5) for _ in range(groups)]
                if sometimes(0.03, "a size of 0"):
                    weights[rng.randrange(groups)] = 0.0
                whole = sum(weights) * rng.choice([1, 1, 0.999, 1.002])
                for g in range(groups):
                    fade = 1 - max(0, low - 60) / 70
                    ratio = max(
                        0.08,
                        1
                        + (level[g] - 1) * fade * (1 + (first - 2010) / 60)
                        + rng.gauss(0, 0.04),
                    )
                    digits = rng.choice([2, 2, 2, 2, 3, 1])
                    printed = f"{ratio:.{digits}f}"
                    if float(printed) == 0:
                        printed = "0.1"
                    q = chance_of(ratio, low)
                    x = q / (1 - q / 2) if kind == "rate" else q
                    per = 5 if unit == 1 else {100: 3, 1000: 2, 100000: 1}[unit]
                    rate = f"{x * unit:.{per}f}"
                    blank = (
                        blank_band
                        or g == gone
                        or rng.random() < p_blank
                        or (quiet and g == quiet[0] and b >= quiet[1])
                    )
                    if blank:
                        if g != gone:
                            tags.add("a blank")
                        mark = rng.choice(["", "", "-", "*", "0", "0.00", "gone"])
                        if mark == "gone" and rng.random() < 0.7:
                            tags.add("a missing row")
                            continue
                        mark = "" if mark == "gone" else mark
                        if holds != "ratio and rate" or rng.random() < 0.6:
                            rate = mark
                        else:
                            tags.add("a rate beside a blank ratio")
                        printed = mark
                    if holds == "ratio":
                        rate = ""
                    if holds == "rate" or (one_sex_ratio and sex == "male"):
                        printed = ""
                    size = weights[g] / whole
                    size = f"{100 * size:.1f}" if percent else f"{size:.3f}"
                    if (
                        no_sizes
                        or g == never_sized
                        or rng.random() < p_size
                    ):
                        size = rng.choice(["", "", "-", "*"])
                        tags.add("a missing size")
                    rows.append(
                        f"{first},{last},{sex},{low},"
                        f"{'' if high is None else high},{g + 1},{size},"
                        f"{printed},{rate},{n + 3}"
                    )
    if holds != "ratio" and sometimes(0.04, "U too small"):
        top = "1", kind
    rng.shuffle(rows)
    text = "\n".join(
        [
            f"T,{covered}",
            f"B,{born}",
            f"U,{top[0]}",
            f"K,{top[1]}",
            HEAD,
            *rows,
        ]
    )
    return text + "\n", tags
