"""Both sortings and the fourth reading on two kinds of invented crowds."""

import random
import sys
import time
from collections import Counter

import pandas as pd

import crowds
import fourth as Q
import mine
import prints2
from tools import E, M, R, attempt, first_copy, np

WAGES = M.average_wages()


def edgy(seed):
    """Few amounts, equal weights and even wages: many places on a cut."""
    rng = random.Random(f"edgy crowd {seed}")
    start = rng.choice([2010, 2010, 2016, 2024])
    end = start + rng.choice([2, 5, 9])
    amounts = rng.choice([[500.0, 1000.0, 2000.0], [0.0, 750.0, 1500.0, 3000.0],
                          [float(100 * n) for n in range(1, 30)]])
    size = rng.choice([[1], [3, 5], [10, 20], [24, 25], [48, 49, 50, 51],
                       [60, 100]])
    weights = rng.choice([[1.0], [1.0], [0.0, 1.0], [0.1, 0.2, 0.3],
                          [2.0, 4.0]])
    births = range(rng.choice([1914, 1930, start - 72]), end - 61)
    births = [b for b in births if rng.random() < 0.8] or [start - 65]
    if size[-1] > 30:
        births = births[-7:]
    number = list(range(1, 60000))
    rng.shuffle(number)
    people = {}
    for born in births:
        for sex in ("female", "male"):
            for _ in range(rng.choice(size)):
                people[number.pop()] = {
                    "born": born, "sex": sex, "aime": rng.choice(amounts),
                    "insured": rng.random() < 0.95,
                    "disabled_from": rng.choice(
                        [None] * 12 + [born + 61, born + 62, born + 63]),
                    "pension": rng.choice([False] * 20 + [True, None]),
                    "totalization": False,
                }
    presence = {year: {} for year in range(start, end + 1)}
    for i in people:
        enter = start if rng.random() < 0.75 else rng.randint(start, end)
        leave = end if rng.random() < 0.8 else rng.randint(enter, end)
        w = rng.choice(weights)
        for year in range(enter, leave + 1):
            presence[year][i] = w
    wages = rng.choice([dict.fromkeys(WAGES, 100.0), WAGES,
                        {y: 100.0 * 2 ** (y % 3) for y in WAGES}])
    return people, presence, True, wages


def even_print(rng):
    """Equal or round sizes, printed years equally far apart."""
    groups = rng.choice([2, 4, 5, 10])
    rows = []
    for year in (2002, 2008, 2014, 2020):
        for sex in ("female", "male"):
            weights = [rng.choice([1, 1, 1, 2, 0]) for _ in range(groups)]
            if not sum(weights):
                weights = [1] * groups
            for low, high in ((55, 61), (62, 69), (70, "")):
                for g, w in enumerate(weights, 1):
                    w = 1 if low < 62 else w
                    rows.append(f"{year},{year},{sex},{low},{high},{g},{w},"
                                f"1.{g},,1")
    return "\n".join(["T,2020", "B,1931", "U,", "K,", prints2.HEAD, *rows]
                     ) + "\n"


def a_print(seed):
    rng = random.Random(f"sizes {seed}")
    if rng.random() < 0.6:
        return even_print(rng)
    k = 0
    while True:
        text, _ = prints2.draw(f"for a crowd {seed} {k}")
        k += 1
        if all(attempt(f)[0] is not None for f in (
                lambda: R.sorting_sizes(first_copy(text)),
                lambda: E.youngest_band_sizes(E.read_copy(text)),
                lambda: mine.arrays(text))):
            return text


def one(seed, kind):
    people, presence, marks, wages = (
        crowds.crowd(seed) if kind == "first" else edgy(seed))
    text = a_print(seed)
    first, second, there = crowds.frames(people, presence, marks)
    a, ea = attempt(lambda: crowds.first_sorting(
        first, there, R.sorting_sizes(first_copy(text)), wages))
    at = E.youngest_band_sizes(E.read_copy(text))
    b, eb = attempt(lambda: E.sort_people(
        second, there, at, wage_at=wages.__getitem__))
    c, ec = attempt(lambda: mine.sort(people, presence, text, wages))
    out = Counter()
    if any(x is None for x in (a, b, c)):
        out["all three stop" if all(x is None for x in (a, b, c)) else "NOT ALL STOP"] += 1
        return out, [ea[:80], eb[:80], ec[:80]]
    key = ["person_id", "year"]
    given = a[0]
    one_ = given.set_index(key)["group"]
    two_ = E.groups_by_year(b, there).set_index(key)["group"].reindex(
        one_.index)
    three = pd.Series({(i, y): g for (y, i), g in c.items()}).reindex(
        one_.index)
    out["person-years"] = len(one_)
    out["in a group"] = int((one_ != "none").sum())
    out["first against second"] = int((one_ != two_).sum())
    out["first against the fourth reading"] = int((one_ != three).sum())
    out["second against the fourth reading"] = int((two_ != three).sum())
    out["people who joined later"] = int(b["joined_later"].sum())
    place = b["place"].to_numpy(dtype=float)
    ok = b["study_sizes"].notna().to_numpy()
    out["people on a cut"] = sum(
        bool((np.abs(np.cumsum(z)[:-1] - p) < 1e-9).any())
        for z, p in zip(b["study_sizes"][ok], place[ok], strict=True))
    out["crowds that pass the check"] = int(E.all_pass(E.check_sorting(
        given, second, there, at, wages.__getitem__)))
    # Would a missing mark, read as unknown, move somebody?
    d, _ = attempt(lambda: mine.sort(
        people, presence, text, wages, missing_mark=True))
    out["other reading shows: a missing mark is unknown"] = int(d != c)
    # Rule 5's counts, with those whose year of birth nobody knows.
    for year, here in presence.items():
        t1 = a[1][year]["people"]
        t2 = E.people_in_none(b, there, year, psid=False).set_index(
            "reason")["people"].rename(
                {"disability benefit by then": "disability benefit by 62"})
        rest = t1 - t2.reindex(t1.index, fill_value=0)
        lost = sum(people[i]["born"] is None for i in here)
        rest["unknown"] -= lost
        out["years"] += 1
        out["years whose counts differ by the unknown births"] += lost > 0
        out["years whose counts differ otherwise"] += bool(rest.any())
    return out, []


def main():
    kind, begin, limit = sys.argv[1], int(sys.argv[2]), float(sys.argv[3])
    start, seed, total, odd = time.time(), begin, Counter(), []
    while time.time() - start < limit:
        out, notes = one(seed, kind)
        total.update(out)
        if notes or out["first against second"] or out[
                "first against the fourth reading"]:
            odd.append((seed, dict(out), notes))
        seed += 1
    print("crowds of the", kind, "kind:", seed - begin, "from seed", begin,
          "seconds", round(time.time() - start))
    for k, v in total.items():
        print("  ", k, v)
    print("  ", len(odd), "odd ones")
    for line in odd[:8]:
        print("    ", line)


if __name__ == "__main__":
    main()
