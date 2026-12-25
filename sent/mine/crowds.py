"""Both sortings on invented crowds, and my own, person by person."""

import random
import sys
import time
from collections import Counter
from multiprocessing import Pool

import pandas as pd

import third as T
from prints import draw
from tools import E, G, Kept, M, R, Refused, attempt, first_copy, np, verdict

WAGES = M.average_wages()


def uneven_wages(rng):
    """Wages that jump, so that a wrong year of the wage shows."""
    return {year: round(rng.uniform(5000, 60000), 2) for year in WAGES}


def crowd(seed):
    """People as plain facts, and who is there with which weight."""
    rng = random.Random(f"crowd {seed}")
    start = rng.choice([2010, 2010, 2014, 2022, 2030])
    end = start + rng.choice([3, 8, 14])
    each = rng.choice([1, 2, 4, 9, 17, 24, 26, 49, 50, 51])
    uneven_counts = rng.random() < 0.5
    equal = rng.random() < 0.5
    marks = rng.random() < 0.8
    people, number = {}, list(range(100, 40000))
    rng.shuffle(number)
    births = sorted({*range(1910, end - 60)})
    if each > 20:  # few birth years are enough then
        first = rng.choice([1915, 1925, start - 70])
        births = [b for b in births if first <= b <= first + 14]
    for born in births:
        for sex in T.SEXES:
            n = rng.randrange(0, 2 * each + 1) if uneven_counts else each
            for _ in range(n):
                aime = round(rng.lognormvariate(7.6, 0.8), rng.choice([0, 2]))
                if rng.random() < 0.3:
                    aime = round(aime, -3)
                people[number.pop()] = {
                    "born": None if rng.random() < 0.005 else born,
                    "sex": sex,
                    "aime": None if rng.random() < 0.03 else float(aime),
                    "insured": rng.choices(
                        [True, False, None], [0.9, 0.08, 0.02]
                    )[0],
                    "disabled_from": rng.choices(
                        [None, "unknown", born + rng.randint(58, 65)],
                        [0.85, 0.02, 0.13],
                    )[0],
                    "pension": rng.choices(
                        [False, True, None], [0.95, 0.03, 0.02]
                    )[0]
                    if marks
                    else None,
                    "totalization": rng.choices(
                        [False, True, None], [0.96, 0.02, 0.02]
                    )[0]
                    if marks
                    else None,
                }
    presence = {year: {} for year in range(start, end + 1)}
    for i in people:
        enter = start if rng.random() < 0.8 else rng.randint(start, end)
        leave = end if rng.random() < 0.7 else enter + rng.randint(0, 11)
        weight = 1.0 if equal else rng.choice([0.0, 0.5, 1.0, 2.5, 7.25])
        for year in range(enter, min(leave, end) + 1):
            presence[year][i] = weight * (
                1 if equal else rng.choice([1, 1, 1.5])
            )
    wages = uneven_wages(rng) if rng.random() < 0.6 else WAGES
    return people, presence, marks, wages


def none(x):
    return np.nan if x is None else x


def frames(people, presence, marks):
    """The same facts in each program's columns."""
    ids = list(people)
    p = [people[i] for i in ids]
    base = pd.DataFrame(
        {
            "person_id": ids,
            "birth_year": [none(x["born"]) for x in p],
            "sex": [x["sex"] for x in p],
            "aime": [none(x["aime"]) for x in p],
        }
    )
    by = {"unknown": np.nan, None: E.NEVER}
    since = [by.get(x["disabled_from"], x["disabled_from"]) for x in p]
    two = base.assign(
        insured_at_62=pd.Series([x["insured"] for x in p], dtype=object),
        first_disability_year=since,
    )
    one = base.assign(insured=two["insured_at_62"])
    one["disability"] = pd.Series(
        [
            None
            if x["disabled_from"] == "unknown" or x["born"] is None
            else x["disabled_from"] is not None
            and x["disabled_from"] <= x["born"] + 62
            for x in p
        ],
        dtype=object,
    )
    if marks:
        for column, name in (
            ("uncovered_pension", "pension"),
            ("totalization", "totalization"),
        ):
            values = pd.Series([x[name] for x in p], dtype=object)
            one[column], two[column] = values, values
    there = pd.DataFrame(
        [
            (i, year, w)
            for year, here in presence.items()
            for i, w in here.items()
        ],
        columns=["person_id", "year", "weight"],
    )
    return one, two, there


def first_sorting(one, there, sizes, wages, groups=G):
    before, parts, counts = None, [], {}
    for year, here in there.groupby("year"):
        table = one.merge(
            here[["person_id", "weight"]], on="person_id", how="left"
        )
        table["alive"] = table["weight"].notna()
        table["weight"] = table["weight"].fillna(0.0)
        before = groups.rank_people(
            table, int(year), sizes=sizes, wages=wages, before=before
        )
        living = table[table["alive"]]
        parts.append(
            pd.DataFrame(
                {
                    "person_id": living["person_id"],
                    "year": int(year),
                    "group": groups.earnings_categories(living, before),
                }
            )
        )
        counts[int(year)] = groups.coverage(table, before)
    return pd.concat(parts, ignore_index=True), counts


def a_print(seed):
    """A print that all three can read, for its sizes."""
    k = 0
    while True:
        text, _ = draw(f"for crowd {seed} {k}")
        k += 1
        reading, _ = attempt(lambda: Kept(text))
        if reading is None:
            continue
        ok, _ = attempt(
            lambda: [reading.cut_sizes(s, 2000) for s in T.SEXES]
        )
        fine, _ = attempt(lambda: R.sorting_sizes(first_copy(text)))
        if ok and fine is not None:
            return text, reading


def one_crowd(seed):
    people, presence, marks, wages = crowd(seed)
    text, reading = a_print(seed)
    one, two, there = frames(people, presence, marks)
    out = Counter(crowds=1, people=len(people))
    a, ea = attempt(
        lambda: first_sorting(
            one, there, R.sorting_sizes(first_copy(text)), wages
        )
    )
    at = E.youngest_band_sizes(E.read_copy(text))
    b, eb = attempt(
        lambda: E.sort_people(two, there, at, wage_at=wages.__getitem__)
    )
    c, ec = attempt(
        lambda: T.sort(people, presence, reading.cut_sizes, wages)
    )
    if a is None or b is None or c is None:
        out["a program or my reading stops"] += 1
        out["all three stop"] += a is None and b is None and c is None
        return seed, out, [ea[:90], eb[:90], ec[:90]]
    given, counts = a
    ours = E.groups_by_year(b, there)
    mine, joined = c
    key = ["person_id", "year"]
    one_ = given.set_index(key)["group"]
    two_ = ours.set_index(key)["group"].reindex(one_.index)
    three = pd.Series(
        {(i, year): g for (year, i), g in mine.items()}
    ).reindex(one_.index)
    out["person-years"] = len(one_)
    if (one_ != three).any():
        # The other reading of the sizes when no band reaches 62.
        last = Kept(text, none_reaches="last")
        again, _ = T.sort(people, presence, last.cut_sizes, wages)
        again = pd.Series(
            {(i, year): g for (year, i), g in again.items()}
        ).reindex(one_.index)
        out["mine apart, then alike with the last band's sizes"] = int(
            (one_ == again).all()
        )
    out["1-2 apart"] = int((one_ != two_).sum())
    out["1-mine apart"] = int((one_ != three).sum())
    out["2-mine apart"] = int((two_ != three).sum())
    out["people in a group"] = int((b["group"] != "none").sum())
    out["people who joined later"] = len(joined)
    out["joined-later marks apart"] = int(
        set(b.loc[b["joined_later"], "person_id"]) != joined
    )
    out["crowds with a list under 50"] = int(
        b["ranked_together"].between(1, 49).any()
    )
    # Rule 23's shares: everybody ranked so far, by the weight they had then.
    then, total = {}, Counter()
    for year in sorted(presence):
        for i, w in presence[year].items():
            g = mine[year, i]
            if g != "none" and i not in then:
                then[i] = w
                total[people[i]["sex"], g] += w
                total[people[i]["sex"]] += w
    shown = E.group_shares(b, psid=False)
    gap = max(
        abs(r.share - total[r.sex, r.group] / total[r.sex])
        for r in shown.itertuples(index=False)
    ) if len(shown) else 0
    out["crowds whose shares differ"] = int(gap > 1e-9)
    verdicts = E.check_sorting(given, two, there, at, wages.__getitem__)
    out["crowds that pass the check"] = int(E.all_pass(verdicts))
    # Does the order in which small lists fill up matter here?
    other, _ = attempt(
        lambda: T.sort(
            people, presence, reading.cut_sizes, wages, small="both"
        )[0]
    )
    if other is not None:
        out["crowds where both years joining at once shows"] = int(
            other != mine
        )
    # Rule 5's counts of people from 62 on, year by year.
    for year, here in presence.items():
        old = [
            i
            for i in here
            if people[i]["born"] is not None
            and year - 1 - people[i]["born"] >= 62
        ]
        nobody = sum(mine[year, i] == "none" for i in old)
        lost = sum(people[i]["born"] is None for i in here)
        t1 = counts[year]["people"]
        t2 = E.people_in_none(b, there, year, psid=False)
        t2 = t2.set_index("reason")["people"]
        n1 = int(t1.drop("in a group").sum())
        n2 = int(t2.drop("in a group", errors="ignore").sum())
        out["years"] += 1
        out["years with somebody of unknown birth year"] += lost > 0
        out["first counts mine plus the unknown births"] += n1 == nobody + lost
        out["second counts mine"] += n2 == nobody
        names = {"disability benefit by then": "disability benefit by 62"}
        t2 = t2.rename(names).reindex(t1.index, fill_value=0)
        rest = t1 - t2
        rest["unknown"] -= lost
        out["years whose reasons differ otherwise"] += bool(rest.any())
        for i in old:
            why = T.reasons(people[i])
            out["reasons without a group"] += bool(why) and (
                mine[year, i] != "none"
            )
    notes = [] if E.all_pass(verdicts) else [verdict(v) for v in verdicts]
    return seed, out, notes


def main():
    begin, end, limit = int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
    start, total, odd = time.time(), Counter(), []
    with Pool(int(sys.argv[4])) as pool:
        for seed, out, notes in pool.imap_unordered(
            one_crowd, range(begin, end)
        ):
            total.update(out)
            if notes or out["1-2 apart"] or out["1-mine apart"]:
                odd.append((seed, dict(out), notes))
            if time.time() - start > limit:
                pool.terminate()
                break
    print("crowds from seed", begin, "seconds", round(time.time() - start))
    for k, v in total.items():
        print(f"  {k}: {v}")
    print(len(odd), "odd ones:")
    for line in sorted(odd, key=lambda x: x[0])[:14]:
        print(line)


if __name__ == "__main__":
    main()
