"""A second kind of awkward print, drawn at random. All of it is invented.

What the first kind rarely has stands here often: bands that begin after 62
or all end before it, gaps, one group blank for long, sizes of 0, printed
years equally far apart, odd spellings of a blank and of a number.
"""

import math
import random

HEAD = "year,year_last,sex,age_lower,age_upper,group,share,ratio,rate,page"
SIGNS = ["", "", "-", "*", "\u2013", "\u2014", "0", "0.000"]


def edges(rng, kind):
    """Bands as first and last age; the last one may be open."""
    if kind == "all young":
        lows = sorted(rng.sample(range(40, 60), rng.randint(1, 2)))
        top = 61
    elif kind == "late":
        lows = sorted(rng.sample(range(63, 96), rng.randint(1, 5)))
        top = 110
    else:
        lows = [rng.choice([50, 55, 58, 60, 61, 62, 62])]
        lows += sorted(rng.sample(range(63, 100), rng.randint(0, 6)))
        top = 115
    out = []
    for low, after in zip(lows, [*lows[1:], None]):
        if after is None:
            end = min(top, low + rng.choice([0, 1, 4, 9, 14]))
            is_open = kind != "all young" and rng.random() < 0.6
            out.append((low, None if is_open else end))
        else:
            cut = rng.choice([0, 0, 0, 0, 1, 2, 5])
            out.append((low, max(low, after - 1 - cut)))
    return out


def spelled(rng, x, digits):
    text = f"{x:.{digits}f}"
    if rng.random() < 0.05 and text.startswith("0."):
        return text[1:]
    if rng.random() < 0.05 and "." not in text:
        return text + "."
    return text


def draw(seed):
    rng = random.Random(f"another kind {seed}")
    tags = set()
    groups = rng.choice([2, 3, 3, 4, 5, 5, 5, 6])
    born = rng.choice([1905, 1920, 1931, 1931, 1940, 1948])
    count = rng.choice([1, 2, 3, 3, 4, 5])
    if rng.random() < 0.5:
        first, step = rng.choice([1998, 2002, 2006, 2008, 2010, 2012]), (
            rng.choice([2, 4, 6]))
        starts = [first + n * step for n in range(count)]
        tags.add("equally far apart")
    else:
        starts = sorted(rng.sample(range(1990, 2025), count))
    spans = {
        y: y + (rng.randint(0, 3) if rng.random() < 0.3 else 0)
        for y in starts
    }
    covered = max(spans.values()) + rng.choice([0, 0, 0, 2, 9])
    holds = rng.choice(["ratio", "ratio", "both", "rate", "rate"])
    kind = rng.choice(["rate", "chance"])
    unit = rng.choice([1, 100, 1000, 100000])
    p_blank = rng.choice([0, 0.05, 0.15, 0.3])
    p_size = rng.choice([0, 0.1, 0.4, 0.8])
    p_zero = rng.choice([0, 0, 0.04, 0.15])
    share_as = rng.choice(["share", "percent", "heads"])
    rows = []
    top_chance = 0.0
    for sex in ("male", "female"):
        level = [rng.uniform(0.3, 2.2) for _ in range(groups)]
        for year in starts:
            if count > 1 and rng.random() < 0.08:
                tags.add("a year for one sex only")
                continue
            shape = rng.choices(["usual", "late", "all young"],
                                [0.72, 0.2, 0.08])[0]
            if shape != "usual":
                tags.add(shape)
            bands = edges(rng, shape)
            long = {}
            if rng.random() < 0.4 and len(bands) > 2:
                tags.add("a group blank for long")
                for g in rng.sample(range(groups), rng.choice([1, 1, 2])):
                    if groups - len(long) > 1:
                        begin = rng.randrange(len(bands) - 1)
                        long[g] = range(begin, begin + rng.randint(2, 4))
            empty = rng.random() < 0.15
            for b, (low, high) in enumerate(bands):
                blank_band = rng.random() < 0.1
                weights = [
                    0.0 if rng.random() < p_zero else rng.uniform(0.1, 2)
                    for _ in range(groups)
                ]
                if 0.0 in weights:
                    tags.add("a size of 0")
                total = sum(weights) or 1.0
                for g in range(groups):
                    age = min(1.0, 0.004 * math.exp(0.085 * (low - 50)))
                    ratio = max(0.05, level[g] * rng.uniform(0.85, 1.15))
                    chance = min(1.0, age * ratio)
                    top_chance = max(top_chance, chance)
                    x = chance if kind == "chance" else (
                        chance / (1 - chance / 2))
                    a = spelled(rng, ratio, rng.choice([1, 2, 2, 3]))
                    r = spelled(rng, x * unit, {1: 5, 100: 3, 1000: 2,
                                                100000: 0}[unit])
                    if (blank_band or b in long.get(g, ())
                            or rng.random() < p_blank):
                        if rng.random() < 0.1:
                            continue
                        a = r = rng.choice(SIGNS)
                    if holds == "ratio":
                        r = ""
                    elif holds == "rate":
                        a = rng.choice(["", "-"])
                    z = weights[g] / total
                    z = {"share": f"{z:.3f}", "percent": f"{100 * z:.1f}",
                         "heads": f"{z * 90000:.0f}"}[share_as]
                    if empty or rng.random() < p_size:
                        z = rng.choice(["", "-", "*"])
                        tags.add("a missing size")
                    rows.append(f"{year},{spans[year]},{sex},{low},"
                                f"{'' if high is None else high},{g + 1},"
                                f"{z},{a},{r},{rng.randint(1, 9)}")
    if holds != "ratio" and rng.random() < 0.03:
        unit = 1
        tags.add("U too small")
    if top_chance == 1.0:
        tags.add("a chance of 1")
    rng.shuffle(rows)
    top = ("", "") if holds == "ratio" else (unit, kind)
    return "\n".join([f"T,{covered}", f"B,{born}", f"U,{top[0]}",
                      f"K,{top[1]}", HEAD, *rows]) + "\n", tags
