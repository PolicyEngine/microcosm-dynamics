"""The fourth reading as arrays, all 91 years, and beside it a sorter."""

import functools
import math

import numpy as np

import fourth as Q

YEARS = range(2010, 2101)
SEXES = ("female", "male")
NAMES = {"before": "before_pandemic"}
TURNED = (1979, 1994, 2002, 2006, 2009, 2010, 2012, 2014, 2017, 2021, 2024)


def stops_as_error(work):
    """The reading's own stop, as the error that every script expects."""

    @functools.wraps(work)
    def call(*args, **how):
        try:
            return work(*args, **how)
        except Q.Refused as said:
            raise ValueError(str(said)) from said

    return call


@stops_as_error
def arrays(text, zero="one", none_reaches="last"):
    """Numbers and sizes by run, cuts of the places, years to list."""
    table = Q.Table(text, zero)
    groups = table.copy.groups
    out = {"numbers": {}, "sizes": {}, "listed": {}}
    for run in table.runs():
        pair = table.sexes["before" if run == "before" else "main"]
        numbers = np.zeros((91, 2, 121, len(groups)))
        sizes = np.full(numbers.shape, np.nan)
        for s, sex in enumerate(SEXES):
            one, made, at = pair[sex], {}, {}
            for y, year in enumerate(YEARS):
                k = table.power(run, year)
                held = max((z for z in one.years if z <= year), default=0)
                if held not in at:
                    at[held] = [one.part(year, age) for age in range(62, 121)]
                for age, part in enumerate(at[held], 62):
                    key = id(part), k
                    if key not in made:
                        made[key] = line(part, k, groups)
                    numbers[y, s, age], sizes[y, s, age] = made[key]
        name = NAMES.get(run, run)
        out["numbers"][name], out["sizes"][name] = numbers, sizes
        years = {2010} | {y for p in pair.values() for y in p.years}
        if run in ("growing", "shrinking"):
            years |= set(range(table.copy.last + 1, 2101))
        out["listed"][name] = {y for y in years if y >= 2010}
    main = table.sexes["main"]
    out["cuts"] = np.array(
        [
            [
                np.cumsum(
                    [float(x) for x in main[s].cut_sizes(t - 62, none_reaches)]
                )[:-1]
                for t in TURNED
            ]
            for s in SEXES
        ]
    )
    return out


def line(part, k, groups):
    """ln(P over its average) for each group, and the sizes."""
    _, _, value, size = part
    share = [float(size[g]) for g in groups]
    if k == 1:
        mean = sum(size[g] * value[g] for g in groups)
        return [math.log(value[g] / mean) for g in groups], share
    p = [float(value[g]) ** float(k) for g in groups]
    mean = math.fsum(s * x for s, x in zip(share, p, strict=True))
    return [math.log(x / mean) for x in p], share


def gap(one, two):
    """The largest difference in any run, year, sex, age and group."""
    if set(one["numbers"]) != set(two["numbers"]):
        return float("inf")
    if one["cuts"].shape != two["cuts"].shape:
        return float("inf")
    worst = float(np.abs(one["cuts"] - two["cuts"]).max(initial=0))
    for run, numbers in one["numbers"].items():
        worst = max(worst, float(np.abs(numbers - two["numbers"][run]).max()))
        size = np.abs(one["sizes"][run] - two["sizes"][run])[:, :, 62:]
        worst = max(worst, float(size.max()))
    return worst


def facts(people, presence, missing_mark=False):
    """People and years in the shape that the fourth reading sorts."""
    crowd = {}
    for year, here in presence.items():
        crowd[year] = []
        for i, weight in here.items():
            x = people[i]
            since = x["disabled_from"]
            if since == "unknown" or since is not None and x["born"] is None:
                disabled = None
            else:
                disabled = since is not None and since <= x["born"] + 62
            marks = [x["pension"], x["totalization"]]
            mark = True if True in marks else False
            if missing_mark and not mark and None in marks:
                mark = None
            crowd[year].append(
                {
                    "id": i, "birth": x["born"], "sex": x["sex"],
                    "aime": x["aime"], "insured": x["insured"],
                    "disabled": disabled, "mark": mark, "weight": weight,
                    "alive": True,
                }
            )
    return crowd


@stops_as_error
def sort(people, presence, text, wages, **how):
    """{(year, person): group as text, or "none"}."""
    main = Q.Table(text).sexes["main"]
    cuts = {}

    def sizes(sex, birth):
        if (sex, birth) not in cuts:
            cuts[sex, birth] = main[sex].cut_sizes(birth)
        return cuts[sex, birth]

    done = Q.sort_people(
        sorted(presence), facts(people, presence, **how), sizes, wages
    )
    return {
        (year, i): "none" if g is None else str(g)
        for year, here in done.items()
        for i, g in here.items()
    }
